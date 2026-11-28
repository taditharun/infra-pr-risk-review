"""Atomic local admission and cache. Distributed Lambda admission requires an adapter."""

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from time import time


class LocalState:
    distributed = False

    def __init__(self, path: Path, settings, clock=time):
        self.path, self.settings, self.clock = Path(path), settings, clock
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(self._connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS usage (bucket TEXT PRIMARY KEY, requests INTEGER, tokens INTEGER, micro_usd INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, expires REAL, value TEXT)")
        self.path.chmod(0o600)

    def _connect(self):
        return sqlite3.connect(self.path, timeout=2)

    def reserve(self, input_tokens: int, output_tokens: int, tenant: str) -> bool:
        if (type(input_tokens) is not int or type(output_tokens) is not int
                or not 0 <= input_tokens <= self.settings.max_input_tokens
                or not 0 <= output_tokens <= self.settings.max_output_tokens):
            return False
        # Conservative planning tariffs: $2/M input and $10/M output. Recheck
        # current model prices before live use; these are not provider billing data.
        tokens = input_tokens + output_tokens
        cost = (input_tokens * 2000000 + output_tokens * 10000000 + 999999) // 1000000
        now = datetime.fromtimestamp(self.clock(), timezone.utc)
        day, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
        buckets = ("day:" + day, "month:" + month, "tenant:" + tenant + ":" + day)
        cfg = self.settings
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            records = [db.execute("SELECT requests,tokens,micro_usd FROM usage WHERE bucket=?", (key,)).fetchone()
                       or (0, 0, 0) for key in buckets]
            if records[0][0] >= cfg.daily_requests or records[2][0] >= cfg.daily_requests:
                return False
            requests, used_tokens, used_cost = records[1]
            if (requests >= cfg.monthly_requests or used_tokens + tokens > cfg.monthly_tokens
                    or used_cost + cost > cfg.monthly_micro_usd):
                return False
            for key, (requests, used_tokens, used_cost) in zip(buckets, records):
                db.execute("INSERT OR REPLACE INTO usage VALUES(?,?,?,?)",
                           (key, requests + 1, used_tokens + tokens, used_cost + cost))
            db.execute("DELETE FROM usage WHERE bucket NOT IN (?,?,?) AND bucket NOT LIKE ?",
                       (*buckets, "%:" + day))
        return True

    def get(self, key):
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM cache WHERE expires<=?", (self.clock(),))
            row = db.execute("SELECT value FROM cache WHERE key=?", (key,)).fetchone()
        if not row:
            return None
        try:
            return json.loads(row[0])
        except (ValueError, TypeError):
            return None

    def put(self, key, value):
        encoded = json.dumps(value, sort_keys=True)
        if len(encoded.encode("utf-8")) > 100000:
            return
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM cache WHERE expires<=?", (self.clock(),))
            db.execute("INSERT OR REPLACE INTO cache VALUES(?,?,?)",
                       (key, self.clock() + self.settings.cache_seconds, encoded))
            db.execute("DELETE FROM cache WHERE key NOT IN (SELECT key FROM cache ORDER BY expires DESC LIMIT 128)")
