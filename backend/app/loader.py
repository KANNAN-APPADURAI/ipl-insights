"""Loads the dataset baked into the Docker image into Supabase.

Runs at start-up. If ipl.meta already holds this image's data version it does
nothing; otherwise it truncates and COPYs every table inside one transaction,
so the site never sees half-loaded data.
"""
import datetime as dt
import gzip
import json
import logging
import os
import time

import psycopg

log = logging.getLogger("ipl.loader")

ORDER = ["matches", "innings", "deliveries", "match_players", "batting", "bowling",
         "fielding", "title_odds", "expected_runs", "season_baselines"]


def read_manifest(data_dir):
    with open(os.path.join(data_dir, "manifest.json")) as f:
        return json.load(f)


def current_version(conninfo):
    with psycopg.connect(conninfo, autocommit=True) as conn:
        row = conn.execute("select value from ipl.meta where key = 'data_version'").fetchone()
        return row[0] if row else None


def load_if_needed(conninfo, data_dir, force=False):
    manifest = read_manifest(data_dir)
    version = manifest["version"]
    if not force and current_version(conninfo) == version:
        log.info("data %s already loaded", version)
        return {"loaded": False, "version": version}
    t0 = time.time()
    with psycopg.connect(conninfo, autocommit=True) as conn:
        conn.execute("set statement_timeout = 0")
        with conn.transaction():
            conn.execute("select pg_advisory_xact_lock(20180407)")
            row = conn.execute("select value from ipl.meta where key = 'data_version'").fetchone()
            if not force and row and row[0] == version:
                return {"loaded": False, "version": version}
            conn.execute("truncate " + ", ".join(f"ipl.{t}" for t in ORDER))
            for t in ORDER:
                info = manifest["tables"][t]
                cols = ", ".join(info["columns"])
                with conn.cursor() as cur:
                    with cur.copy(f"copy ipl.{t} ({cols}) from stdin with (format csv, header true)") as cp:
                        with gzip.open(os.path.join(data_dir, info["file"]), "rb") as f:
                            while True:
                                chunk = f.read(1 << 16)
                                if not chunk:
                                    break
                                cp.write(chunk)
                log.info("loaded %s (%s rows)", t, info["rows"])
            meta = {
                "data_version": version,
                "loaded_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "generated_at": manifest.get("generated_at"),
                "source": manifest.get("source"),
                "seasons": json.dumps(manifest.get("seasons")),
                "first_innings_average": str(manifest.get("first_innings_average")),
            }
            for k, v in meta.items():
                conn.execute("insert into ipl.meta (key, value) values (%s, %s) "
                             "on conflict (key) do update set value = excluded.value", (k, str(v)))
    took = round(time.time() - t0, 1)
    log.info("data %s loaded in %ss", version, took)
    return {"loaded": True, "version": version, "seconds": took}
