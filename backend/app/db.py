"""Database access: finds a working Supabase connection, then pools it.

Supabase's direct host is IPv6-only, so on Render we go through the Supavisor
pooler (session mode, port 5432) with the user `ipl_app.<project_ref>`.
Pooler hostnames differ between clusters, so both known patterns are tried.
"""
import logging
import os

import psycopg
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

log = logging.getLogger("ipl.db")


def _candidates():
    url = os.environ.get("DATABASE_URL")
    if url:
        yield "DATABASE_URL", url
        return
    ref = os.environ.get("SUPABASE_PROJECT_REF")
    pw = os.environ.get("DB_PASSWORD")
    if not (ref and pw):
        raise RuntimeError("Set DATABASE_URL, or SUPABASE_PROJECT_REF and DB_PASSWORD")
    region = os.environ.get("SUPABASE_REGION", "ap-southeast-1")
    user = os.environ.get("DB_USER", "ipl_app")
    hosts = [h.strip() for h in os.environ.get("DB_HOSTS", "").split(",") if h.strip()] or [
        f"aws-0-{region}.pooler.supabase.com", f"aws-1-{region}.pooler.supabase.com"]
    common = dict(port=5432, dbname="postgres", password=pw, sslmode="require",
                  connect_timeout=10, application_name="ipl-insights-api")
    for h in hosts:
        yield h, make_conninfo(host=h, user=f"{user}.{ref}", **common)
    yield f"db.{ref}.supabase.co", make_conninfo(host=f"db.{ref}.supabase.co", user=user, **common)


class Database:
    def __init__(self):
        self.pool = None
        self.conninfo = None
        self.host = None

    def connect(self):
        errors = []
        for label, ci in _candidates():
            try:
                with psycopg.connect(ci, autocommit=True) as c:
                    c.execute("select 1")
                self.conninfo, self.host = ci, label
                self.pool = ConnectionPool(
                    ci, min_size=1, max_size=int(os.environ.get("DB_POOL_MAX", "4")), timeout=30, open=True,
                    kwargs={"prepare_threshold": None, "row_factory": dict_row})
                log.info("database connected via %s", label)
                return label
            except Exception as e:  # noqa: BLE001 - report every candidate
                msg = f"{label}: {type(e).__name__}: {str(e).strip()[:240]}"
                errors.append(msg)
                log.warning("db candidate failed %s", msg)
        raise RuntimeError("no database connection worked -> " + " | ".join(errors))

    def query(self, sql, params=None):
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params or {})
                return cur.fetchall() if cur.description else []

    def query_readonly(self, sql, params=None, timeout_ms=8000):
        """For user-built explorer queries: read-only transaction with a time limit."""
        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("set transaction read only")
                    cur.execute(f"set local statement_timeout = {int(timeout_ms)}")
                    cur.execute(sql, params or {})
                    cols = [d.name for d in cur.description]
                    return cols, cur.fetchall()
