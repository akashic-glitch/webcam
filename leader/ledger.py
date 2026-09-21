"""
Resumable, idempotent ledger of referral processing state.

Backed by SQLite so a multi-day, multi-session backlog catch-up can always
answer "what's left to do" without replaying already-done work, and so a
partial failure on one referral is recorded per field-group rather than as
one pass/fail per referral (see CLAUDE.md's resilience requirements).

Status values used for a field group: "pending", "done", or "failed: <reason>".
A referral counts as fully done only when every field group it's been asked
about is "done".
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_LEDGER_PATH = Path("ledger.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS referrals (
    referral_id TEXT PRIMARY KEY,
    field_group_status TEXT NOT NULL DEFAULT '{}',
    lead_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Ledger:
    def __init__(self, path: Path | str = DEFAULT_LEDGER_PATH):
        self.path = Path(path)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        with self._cursor() as cur:
            cur.execute(_SCHEMA)

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Ledger":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    @contextmanager
    def _cursor(self):
        cur = self._conn.cursor()
        try:
            yield cur
            self._conn.commit()
        finally:
            cur.close()

    def _get_row(self, referral_id: str) -> sqlite3.Row | None:
        with self._cursor() as cur:
            cur.execute(
                "SELECT * FROM referrals WHERE referral_id = ?", (referral_id,)
            )
            return cur.fetchone()

    def is_done(self, referral_id: str, required_groups: set[str]) -> bool:
        # A referral is done once every group in required_groups is recorded as 'done'.
        row = self._get_row(referral_id)
        if row is None:
            return False
        statuses = json.loads(row["field_group_status"])
        return all(statuses.get(g) == "done" for g in required_groups)

    def all_groups_false(self, referral_id: str, groups: set[str]) -> bool:
        row = self._get_row(referral_id)
        if row is None:
            return True
        statuses = json.loads(row["field_group_status"])
        return all(not bool(statuses.get(g)) for g in groups)

    def is_group_true(self, referral_id: str, group: str) -> bool:
        statuses = self.get_field_group_status(referral_id)
        return bool(statuses.get(group))

    def get_pending(self,
        referral_ids: list[str],
        excluded_groups: set[str],
        required_groups: set[str]) -> list[str]:
        """Filter referral_ids down to those which have no groups in the excluded set
           and all groups in the required set."""
        refs = [rid for rid in referral_ids if self.all_groups_false(rid, excluded_groups)]
        return [rid for rid in refs if self.is_done(rid, required_groups)]

    def upsert_field_group(
        self,
        referral_id: str,
        group: str,
        status: str,
        lead_partial: dict | None = None,
    ) -> None:
        """Record the outcome of scraping one field group for one referral.

        Merges into whatever field-group statuses and partial Lead data are
        already recorded for this referral_id, so repeated/resumed runs
        never lose prior progress and never duplicate rows.

        lead_partial must be JSON-serializable (this is persisted via
        json.dumps) - e.g. dates need to be ISO strings, not `date` objects.
        `Lead.model_dump(by_alias=True, mode="json")` gives you that for free.
        """
        row = self._get_row(referral_id)
        now = _now()
        if row is None:
            statuses = {}
            lead_data = {}
            created_at = now
        else:
            statuses = json.loads(row["field_group_status"])
            lead_data = json.loads(row["lead_json"])
            created_at = row["created_at"]

        statuses[group] = status
        if lead_partial:
            lead_data.update(lead_partial)

        with self._cursor() as cur:
            cur.execute(
                """
                INSERT INTO referrals
                    (referral_id, field_group_status, lead_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(referral_id) DO UPDATE SET
                    field_group_status = excluded.field_group_status,
                    lead_json = excluded.lead_json,
                    updated_at = excluded.updated_at
                """,
                (
                    referral_id,
                    json.dumps(statuses),
                    json.dumps(lead_data),
                    created_at,
                    now,
                ),
            )

    def get_lead_data(self, referral_id: str) -> dict:
        row = self._get_row(referral_id)
        return json.loads(row["lead_json"]) if row else {}

    def get_field_group_status(self, referral_id: str) -> dict:
        row = self._get_row(referral_id)
        return json.loads(row["field_group_status"]) if row else {}

    def all_referral_ids(self) -> list[str]:
        with self._cursor() as cur:
            cur.execute("SELECT referral_id FROM referrals ORDER BY created_at")
            return [row["referral_id"] for row in cur.fetchall()]

    def summarize_run(self, required_groups: set[str] | None = None) -> dict:
        """Counts of fully-done, in-progress, and failed referrals, plus the failures.

        If required_groups is omitted, "done" falls back to "every group recorded
        so far for this referral is 'done'" (a heuristic - fine for a diagnostic
        summary, but pass required_groups for the same precise check is_done() uses).
        """
        with self._cursor() as cur:
            cur.execute("SELECT referral_id, field_group_status FROM referrals")
            rows = cur.fetchall()

        done = 0
        failed: dict[str, list[str]] = {}
        pending = 0
        for row in rows:
            statuses = json.loads(row["field_group_status"])
            failing_groups = [g for g, s in statuses.items() if s.startswith("failed")]
            if failing_groups:
                failed[row["referral_id"]] = failing_groups
                continue
            if required_groups is not None:
                is_row_done = all(statuses.get(g) == "done" for g in required_groups)
            else:
                is_row_done = bool(statuses) and all(s == "done" for s in statuses.values())
            if is_row_done:
                done += 1
            else:
                pending += 1

        return {
            "total": len(rows),
            "done": done,
            "pending": pending,
            "failed": failed,
        }
