#!/usr/bin/env python3
"""
trex_results_db.py - SQLite Results Database for TRex

Stores smoke test, stress test, and L7 test results for trend analysis and
regression detection.

Schema:
    tests(test_id, type, status, created_at, finished_at, params, result)
    trends(test_id, pps, tx_pkts, rx_pkts, loss_pct, tx_bps, recorded_at)

Usage:
    from trex_results_db import ResultsDB
    db = ResultsDB("trex_results.db")
    db.record_test(test_id, "smoke", {...}, {...})
    db.get_recent_tests(limit=10)
    db.get_trend_by_pps()
"""
import sqlite3
import json
import logging
from datetime import datetime

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(__import__("sys").stdout)]
)
logger = logging.getLogger("trex_results_db")


class ResultsDB:
    def __init__(self, db_path="trex_results.db"):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        cur = self.conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tests (
                test_id      TEXT PRIMARY KEY,
                type         TEXT NOT NULL,
                status       TEXT NOT NULL,
                created_at   TEXT NOT NULL,
                finished_at  TEXT,
                params       TEXT,
                result       TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS trends (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                test_id      TEXT NOT NULL,
                pps          REAL,
                tx_pkts      INTEGER,
                rx_pkts      INTEGER,
                loss_pct     REAL,
                tx_bps       REAL,
                recorded_at  TEXT NOT NULL,
                FOREIGN KEY(test_id) REFERENCES tests(test_id)
            )
        """)
        self.conn.commit()

    def record_test(self, test_id, test_type, status, params=None, result=None, finished_at=None):
        """Insert or update a test record."""
        cur = self.conn.cursor()
        cur.execute("""
            INSERT OR REPLACE INTO tests (test_id, type, status, created_at, finished_at, params, result)
            VALUES (?, ?, ?, COALESCE((SELECT created_at FROM tests WHERE test_id=?), ?), ?, ?, ?)
        """, (
            test_id,
            test_type,
            status,
            test_id,
            datetime.utcnow().isoformat(),
            finished_at or datetime.utcnow().isoformat(),
            json.dumps(params) if params else None,
            json.dumps(result) if result else None,
        ))
        self.conn.commit()

        # Also record a trend row if result contains PPS-related metrics
        if result and "pps" in result:
            self._record_trend(test_id, result)

    def _record_trend(self, test_id, result):
        cur = self.conn.cursor()
        cur.execute("""
            INSERT INTO trends (test_id, pps, tx_pkts, rx_pkts, loss_pct, tx_bps, recorded_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            test_id,
            result.get("pps"),
            result.get("tx_pkts"),
            result.get("rx_pkts"),
            result.get("loss_pct"),
            result.get("tx_bps"),
            datetime.utcnow().isoformat(),
        ))
        self.conn.commit()

    def get_test(self, test_id):
        cur = self.conn.cursor()
        cur.execute("SELECT * FROM tests WHERE test_id = ?", (test_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    def get_recent_tests(self, limit=20, test_type=None):
        cur = self.conn.cursor()
        if test_type:
            cur.execute("SELECT * FROM tests WHERE type = ? ORDER BY created_at DESC LIMIT ?", (test_type, limit))
        else:
            cur.execute("SELECT * FROM tests ORDER BY created_at DESC LIMIT ?", (limit,))
        return [dict(r) for r in cur.fetchall()]

    def get_trend_by_pps(self, test_type="stress"):
        """Return average loss/tx_bps grouped by PPS for trend analysis."""
        cur = self.conn.cursor()
        cur.execute("""
            SELECT t.pps,
                   AVG(t.loss_pct) AS avg_loss_pct,
                   AVG(t.tx_bps)   AS avg_tx_bps,
                   COUNT(*)        AS sample_count
            FROM trends t
            JOIN tests ts ON ts.test_id = t.test_id
            WHERE ts.type = ?
            GROUP BY t.pps
            ORDER BY t.pps
        """, (test_type,))
        return [dict(r) for r in cur.fetchall()]

    def get_regression_summary(self, threshold_loss_pct=1.0):
        """Identify PPS levels where loss exceeds threshold (potential regressions)."""
        cur = self.conn.cursor()
        cur.execute("""
            SELECT t.pps, AVG(t.loss_pct) AS avg_loss_pct
            FROM trends t
            JOIN tests ts ON ts.test_id = t.test_id
            GROUP BY t.pps
            HAVING avg_loss_pct > ?
            ORDER BY t.pps
        """, (threshold_loss_pct,))
        return [dict(r) for r in cur.fetchall()]

    def close(self):
        self.conn.close()


if __name__ == "__main__":
    import sys
    db = ResultsDB(sys.argv[1] if len(sys.argv) > 1 else "trex_results.db")
    print("Recent tests:")
    for t in db.get_recent_tests(limit=5):
        print(f"  {t['test_id']} | {t['type']} | {t['status']} | {t['created_at']}")
    print("\nTrend by PPS:")
    for row in db.get_trend_by_pps():
        print(f"  PPS={row['pps']} | avg_loss={row['avg_loss_pct']:.2f}% | avg_tx_bps={row['avg_tx_bps']:.2f} | n={row['sample_count']}")
    db.close()