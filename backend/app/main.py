"""IPL Insights API (FastAPI).

Start-up connects to Supabase and loads the dataset baked into the image
(only when its version changed). Data is historical and read-only, so results
are cached in memory and marked cacheable for the Cloudflare edge.
"""
import base64
import json
import logging
import os
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import explorer, leaders, matchup, pitch, players, season
from app.db import Database
from app.loader import load_if_needed, read_manifest
from app.teams import FORMER_NAMES, team_color, team_short

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("ipl.api")

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "data"))
# The site's Cloudflare Worker is the only client. It signs every request with an Ed25519 key that
# exists only in Cloudflare; this service holds the public half (EDGE_PUBLIC_KEY, base64url). Anything
# unsigned, wrongly signed or older than MAX_SKEW_S gets 403, and /api/health without a signature
# shows only a bare status. Unset = local development (open).
EDGE_PUBLIC_KEY = os.environ.get("EDGE_PUBLIC_KEY", "").strip()
MAX_SKEW_S = 300
# Browsers may read responses only on the site itself (defence in depth: browsers never call this
# API directly, the Worker does).
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "https://ipl.kannanappadurai.com").split(",") if o.strip()]
db = Database()
STATE = {"status": "starting", "detail": None, "version": None, "db_host": None, "started": time.time()}

# ---------------------------------------------------------------- caching
_CACHE: "OrderedDict[str, object]" = OrderedDict()
_CACHE_MAX = 600
_cache_lock = threading.Lock()


def cached(key, fn):
    with _cache_lock:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    val = fn()
    with _cache_lock:
        _CACHE[key] = val
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return val


def init_background():
    """Connect and load, retrying with back-off (e.g. a paused free-tier database)."""
    attempt = 0
    while True:
        try:
            STATE["status"] = "connecting"
            if db.pool is None:
                STATE["db_host"] = db.connect()
            STATE["status"] = "loading"
            res = load_if_needed(db.conninfo, DATA_DIR, force=os.environ.get("FORCE_RELOAD") == "1")
            STATE["version"] = res["version"]
            with _cache_lock:
                _CACHE.clear()
            STATE["status"] = "ready"
            STATE["detail"] = res
            log.info("ready: %s", res)
            return
        except Exception as e:  # noqa: BLE001
            attempt += 1
            STATE["status"] = "error"
            STATE["detail"] = str(e)[:1200]
            wait = min(120, 5 * 2 ** min(attempt, 5))
            log.exception("start-up failed (attempt %s), retrying in %ss", attempt, wait)
            time.sleep(wait)


@asynccontextmanager
async def lifespan(_app):
    threading.Thread(target=init_background, daemon=True).start()
    yield


app = FastAPI(title="IPL Insights API", version="1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["GET"], max_age=600)


@app.middleware("http")
async def cache_headers(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if request.method == "GET" and path.startswith("/api/") and response.status_code == 200:
        if path == "/api/health":
            response.headers["Cache-Control"] = "no-store"
        elif path == "/api/meta":
            response.headers["Cache-Control"] = "public, max-age=60, s-maxage=300"
        else:
            response.headers["Cache-Control"] = "public, max-age=600, s-maxage=604800"
    return response


def _b64url(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


VERIFIER = Ed25519PublicKey.from_public_bytes(_b64url(EDGE_PUBLIC_KEY)) if EDGE_PUBLIC_KEY else None


def signed_by_edge(request: Request) -> bool:
    """x-edge-sig must be the Worker's signature over "<x-edge-ts>\n<METHOD>\n<path?query as sent>"."""
    if VERIFIER is None:
        return True
    try:
        ts = int(request.headers.get("x-edge-ts", ""))
        sig = _b64url(request.headers.get("x-edge-sig", ""))
    except ValueError:
        return False
    if abs(time.time() - ts) > MAX_SKEW_S:
        return False
    target = request.scope.get("raw_path") or request.url.path.encode()
    if request.scope.get("query_string"):
        target += b"?" + request.scope["query_string"]
    try:
        VERIFIER.verify(sig, f"{ts}\n{request.method}\n".encode() + target)
        return True
    except InvalidSignature:
        return False


@app.middleware("http")   # registered last, so it runs first
async def edge_gate(request: Request, call_next):
    if request.method == "OPTIONS":
        return await call_next(request)
    ok = signed_by_edge(request)
    request.state.edge_ok = ok
    if not ok and request.headers.get("x-edge-sig"):
        log.warning("rejected an edge signature for %s", request.url.path)
    if not ok and request.url.path != "/api/health":
        return JSONResponse({"detail": "Forbidden"}, status_code=403, headers={"Cache-Control": "no-store"})
    return await call_next(request)


def ready():
    if STATE["status"] != "ready":
        raise HTTPException(503, detail={"status": STATE["status"],
                                         "message": "The data is still loading, try again in a few seconds."})


def rng(season_=None, d_from=None, d_to=None):
    return season.parse_range(db, season_, d_from, d_to)


# ---------------------------------------------------------------- routes
@app.get("/")
def root():
    return {"service": "IPL Insights API", "docs": "/docs", "health": "/api/health"}


@app.get("/api/health")
def health(request: Request, deep: int = 0):
    if not getattr(request.state, "edge_ok", False):
        return {"status": "ok" if STATE["status"] == "ready" else "starting"}
    out = {"status": STATE["status"], "version": STATE["version"], "db_host": STATE["db_host"],
           "uptime_s": round(time.time() - STATE["started"])}
    if STATE["status"] == "error":
        out["detail"] = STATE["detail"]
    if deep and STATE["status"] == "ready":
        out["matches"] = db.query("select count(*)::int as n from ipl.matches")[0]["n"]
    return out


@app.get("/api/meta")
def meta():
    ready()

    def build():
        seasons = db.query("""
            select m.season, min(m.match_date) as start, max(m.match_date) as "end", count(*)::int as matches,
                   b.champion, b.runner_up, b.avg_first_innings
            from ipl.matches m left join ipl.season_baselines b on b.season = m.season
            group by m.season, b.champion, b.runner_up, b.avg_first_innings order by m.season""")
        teams = db.query("""
            select team, min(season)::int as first_season, max(season)::int as last_season, count(*)::int as matches
            from (select team1 as team, season from ipl.matches union all select team2, season from ipl.matches) x
            group by team order by team""")
        for t in teams:
            t.update(short=team_short(t["team"]), color=team_color(t["team"]), former=FORMER_NAMES.get(t["team"]))
        venues = db.query("select venue, max(city) as city, count(*)::int as matches from ipl.matches "
                          "group by venue order by matches desc, venue")
        players = [r["player"] for r in db.query("select distinct player from ipl.match_players order by player")]
        info = {r["key"]: r["value"] for r in db.query("select key, value from ipl.meta")}
        return {"seasons": seasons, "teams": teams, "venues": venues, "players": players,
                "date_min": seasons[0]["start"] if seasons else None,
                "date_max": seasons[-1]["end"] if seasons else None,
                "data": {"version": info.get("data_version"), "loaded_at": info.get("loaded_at"),
                         "generated_at": info.get("generated_at"), "source": "Cricsheet (cricsheet.org)",
                         "first_innings_average": info.get("first_innings_average")},
                "explorer": explorer.schema()}
    return cached("meta", build)


@app.get("/api/season/{season_id}")
def season_view(season_id: int):
    ready()
    return cached(f"season:{season_id}", lambda: season.season_summary(db, season_id))


@app.get("/api/leaders")
def leaders_view(category: str = "batting", season_: int | None = Query(None, alias="season"),
                 d_from: str | None = Query(None, alias="from"), d_to: str | None = Query(None, alias="to"),
                 sort: str | None = None, minimum: int | None = Query(None, alias="min"), limit: int = 25):
    ready()
    f, t = rng(season_, d_from, d_to)
    key = f"leaders:{category}:{f}:{t}:{sort}:{minimum}:{limit}"
    return cached(key, lambda: leaders.leaders(db, category, f, t, sort, minimum, limit))


@app.get("/api/tiers")
def tiers_view(season_: int | None = Query(None, alias="season"),
               d_from: str | None = Query(None, alias="from"), d_to: str | None = Query(None, alias="to")):
    ready()
    f, t = rng(season_, d_from, d_to)
    return cached(f"tiers:{f}:{t}", lambda: players.tiers(db, f, t))


@app.get("/api/compare")
def compare_view(a: str, b: str, season_: int | None = Query(None, alias="season"),
                 d_from: str | None = Query(None, alias="from"), d_to: str | None = Query(None, alias="to")):
    ready()
    f, t = rng(season_, d_from, d_to)
    return cached(f"compare:{a}:{b}:{f}:{t}", lambda: players.compare(db, a, b, f, t))


@app.get("/api/matchup")
def matchup_view(team_a: str, team_b: str, d_from: str | None = Query(None, alias="from"),
                 d_to: str | None = Query(None, alias="to"), half_life: int = 365):
    ready()
    f, t = rng(None, d_from, d_to)
    half_life = max(30, min(half_life, 3650))
    key = f"matchup:{team_a}:{team_b}:{f}:{t}:{half_life}"
    return cached(key, lambda: matchup.matchup(db, team_a, team_b, f, t, half_life))


@app.get("/api/pitch")
def pitch_view(d_from: str | None = Query(None, alias="from"), d_to: str | None = Query(None, alias="to"),
               venue: str | None = None, team_a: str | None = None, team_b: str | None = None,
               only_h2h: int = 0):
    ready()
    f, t = rng(None, d_from, d_to)
    key = f"pitch:{f}:{t}:{venue}:{team_a}:{team_b}:{only_h2h}"
    return cached(key, lambda: pitch.pitch_report(db, f, t, venue, team_a, team_b, bool(only_h2h)))


@app.get("/api/explore")
def explore_view(spec: str):
    ready()
    if len(spec) > 4000:
        raise HTTPException(400, "spec too long")
    try:
        canonical = json.dumps(json.loads(spec), sort_keys=True)
    except json.JSONDecodeError:
        raise HTTPException(400, "spec must be JSON")
    return cached(f"explore:{canonical}", lambda: explorer.run(db, canonical))


@app.get("/api/version")
def version():
    try:
        m = read_manifest(DATA_DIR)
        return {"image_data_version": m["version"], "seasons": m["seasons"], "generated_at": m["generated_at"]}
    except FileNotFoundError:
        return JSONResponse({"error": "no dataset in image"}, status_code=500)
