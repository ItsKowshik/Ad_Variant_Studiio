"""Usage log in SQLite: who ran what, how much was kept, and which rules rejected variants."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .models import RunResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    user TEXT NOT NULL,
    game TEXT NOT NULL,
    platform TEXT NOT NULL,
    backend TEXT NOT NULL,
    requested INTEGER NOT NULL,
    kept INTEGER NOT NULL,
    rejected INTEGER NOT NULL,
    rounds INTEGER NOT NULL,
    seconds REAL NOT NULL,
    synthetic INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS rejections (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    variant_id TEXT NOT NULL,
    rule TEXT NOT NULL,
    message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_ts ON runs(ts);
"""


class UsageStore:
    def __init__(self, path: str | Path = "usage.db"):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def log_run(self, result: RunResult, user: str, backend: str, ts: datetime | None = None,
                synthetic: bool = False) -> int:
        ts = ts or datetime.now(timezone.utc)
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO runs (ts,user,game,platform,backend,requested,kept,rejected,rounds,seconds,synthetic) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (ts.isoformat(), user, result.brief.game, result.brief.platform, backend,
                 result.requested, len(result.kept), len(result.rejected), result.rounds,
                 result.seconds, int(synthetic)),
            )
            run_id = cur.lastrowid
            self.conn.executemany(
                "INSERT INTO rejections (run_id,variant_id,rule,message) VALUES (?,?,?,?)",
                [(run_id, v.id, r.rule, r.message) for v, rs in result.rejected for r in rs],
            )
        return run_id

    def report(self, synthetic: bool | None = None) -> dict:
        """Usage summary. synthetic=None counts everything, True only simulated, False only real."""
        where, args = "", []
        if synthetic is not None:
            where, args = "WHERE synthetic = ?", [int(synthetic)]

        def one(sql: str, extra: list | None = None):
            return self.conn.execute(sql, (extra if extra is not None else args)).fetchall()

        tot = one(f"SELECT COUNT(*) n, COALESCE(SUM(requested),0) req, COALESCE(SUM(kept),0) kept, "
                  f"COALESCE(SUM(rejected),0) rej, COALESCE(AVG(rounds),0) rounds, "
                  f"COALESCE(AVG(seconds),0) secs FROM runs {where}")[0]
        produced = tot["kept"] + tot["rej"]
        by_day = [dict(r) for r in one(
            f"SELECT substr(ts,1,10) day, COUNT(*) runs, SUM(kept) kept, SUM(rejected) rejected "
            f"FROM runs {where} GROUP BY day ORDER BY day")]
        by_user = [dict(r) for r in one(
            f"SELECT user, COUNT(*) runs, SUM(kept) kept, SUM(rejected) rejected "
            f"FROM runs {where} GROUP BY user ORDER BY runs DESC, user")]
        rule_where = "WHERE r.synthetic = ?" if synthetic is not None else ""
        by_rule = [dict(r) for r in self.conn.execute(
            f"SELECT x.rule rule, COUNT(*) rejections FROM rejections x JOIN runs r ON r.id = x.run_id "
            f"{rule_where} GROUP BY x.rule ORDER BY rejections DESC, x.rule", args).fetchall()]
        return {
            "runs": tot["n"],
            "variants_requested": tot["req"],
            "variants_kept": tot["kept"],
            "variants_rejected": tot["rej"],
            "keep_rate": round(tot["kept"] / produced, 4) if produced else 0.0,
            "avg_rounds": round(tot["rounds"], 3),
            "avg_run_seconds": round(tot["secs"], 5),
            "by_day": by_day,
            "by_user": by_user,
            "by_rule": by_rule,
        }
