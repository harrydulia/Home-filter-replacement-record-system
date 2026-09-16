from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator


SCHEMA_VERSION = 1


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class FilterState:
    id: int
    code: str
    stage: str
    name: str
    cycle_days: int
    warning_days: int
    active: bool
    sort_order: int
    last_replaced_on: date | None
    next_due_on: date | None
    days_remaining: int | None
    days_used: int | None
    progress_percent: int
    status: str
    status_label: str
    recommendation: str


class Database:
    def __init__(self, db_path: str | Path, seed_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.seed_path = Path(seed_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        schema = """
        CREATE TABLE IF NOT EXISTS app_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS filters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL UNIQUE,
            stage TEXT NOT NULL,
            name TEXT NOT NULL,
            cycle_days INTEGER NOT NULL CHECK (cycle_days > 0),
            warning_days INTEGER NOT NULL DEFAULT 14 CHECK (warning_days >= 0),
            active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS replacements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filter_id INTEGER NOT NULL REFERENCES filters(id) ON DELETE CASCADE,
            replaced_on TEXT NOT NULL,
            recommended_on TEXT,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(filter_id, replaced_on)
        );

        CREATE TABLE IF NOT EXISTS push_subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            endpoint TEXT NOT NULL UNIQUE,
            p256dh TEXT NOT NULL,
            auth TEXT NOT NULL,
            user_agent TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS reminder_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filter_id INTEGER NOT NULL REFERENCES filters(id) ON DELETE CASCADE,
            subscription_id INTEGER NOT NULL REFERENCES push_subscriptions(id) ON DELETE CASCADE,
            due_date TEXT NOT NULL,
            reminder_kind TEXT NOT NULL,
            sent_at TEXT NOT NULL,
            UNIQUE(filter_id, subscription_id, due_date, reminder_kind)
        );

        CREATE INDEX IF NOT EXISTS idx_replacements_filter_date
            ON replacements(filter_id, replaced_on);
        CREATE INDEX IF NOT EXISTS idx_reminder_logs_lookup
            ON reminder_logs(filter_id, subscription_id, due_date, reminder_kind);
        """
        with self.connect() as conn:
            conn.executescript(schema)
            conn.execute(
                "INSERT OR REPLACE INTO app_meta(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
        self.seed_if_empty()

    def seed_if_empty(self) -> None:
        with self.connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM filters").fetchone()[0]
            if count:
                return

            payload = json.loads(self.seed_path.read_text(encoding="utf-8"))
            now = utc_now_iso()
            ids: dict[str, int] = {}
            for item in payload["filters"]:
                cur = conn.execute(
                    """
                    INSERT INTO filters(
                        code, stage, name, cycle_days, warning_days,
                        active, sort_order, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (
                        item["code"],
                        item["stage"],
                        item["name"],
                        int(item["cycle_days"]),
                        int(item.get("warning_days", 14)),
                        int(item.get("sort_order", 0)),
                        now,
                        now,
                    ),
                )
                ids[item["code"]] = int(cur.lastrowid)

            for record in payload["replacements"]:
                conn.execute(
                    """
                    INSERT INTO replacements(
                        filter_id, replaced_on, recommended_on, notes,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ids[record["filter_code"]],
                        record["replaced_on"],
                        record.get("recommended_on"),
                        record.get("notes", ""),
                        now,
                        now,
                    ),
                )

            conn.execute(
                "INSERT OR REPLACE INTO app_meta(key, value) VALUES('seed_source', ?)",
                (payload.get("source", "original spreadsheet"),),
            )
            conn.execute(
                "INSERT OR REPLACE INTO app_meta(key, value) VALUES('seeded_at', ?)",
                (now,),
            )

    def list_filters(self, include_inactive: bool = True) -> list[sqlite3.Row]:
        where = "" if include_inactive else "WHERE active = 1"
        with self.connect() as conn:
            return list(
                conn.execute(
                    f"SELECT * FROM filters {where} ORDER BY sort_order, id"
                ).fetchall()
            )

    def get_filter(self, filter_id: int) -> sqlite3.Row | None:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM filters WHERE id = ?", (filter_id,)
            ).fetchone()

    def get_filter_by_code(self, code: str) -> sqlite3.Row | None:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM filters WHERE UPPER(code) = UPPER(?)", (code,)
            ).fetchone()

    def add_filter(
        self,
        *,
        code: str,
        stage: str,
        name: str,
        cycle_days: int,
        warning_days: int,
        sort_order: int = 0,
    ) -> int:
        now = utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO filters(
                    code, stage, name, cycle_days, warning_days,
                    active, sort_order, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    code.strip().upper(),
                    stage.strip(),
                    name.strip(),
                    cycle_days,
                    warning_days,
                    sort_order,
                    now,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def update_filter(
        self,
        filter_id: int,
        *,
        code: str,
        stage: str,
        name: str,
        cycle_days: int,
        warning_days: int,
        active: bool,
        sort_order: int,
    ) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE filters
                SET code = ?, stage = ?, name = ?, cycle_days = ?,
                    warning_days = ?, active = ?, sort_order = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    code.strip().upper(),
                    stage.strip(),
                    name.strip(),
                    cycle_days,
                    warning_days,
                    1 if active else 0,
                    sort_order,
                    now,
                    filter_id,
                ),
            )

    def add_replacement(
        self,
        *,
        filter_id: int,
        replaced_on: date,
        recommended_on: date | None,
        notes: str,
    ) -> int:
        now = utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO replacements(
                    filter_id, replaced_on, recommended_on, notes,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    filter_id,
                    replaced_on.isoformat(),
                    recommended_on.isoformat() if recommended_on else None,
                    notes.strip(),
                    now,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def update_replacement(
        self,
        record_id: int,
        *,
        filter_id: int,
        replaced_on: date,
        recommended_on: date | None,
        notes: str,
    ) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE replacements
                SET filter_id = ?, replaced_on = ?, recommended_on = ?,
                    notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    filter_id,
                    replaced_on.isoformat(),
                    recommended_on.isoformat() if recommended_on else None,
                    notes.strip(),
                    now,
                    record_id,
                ),
            )

    def delete_replacement(self, record_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM replacements WHERE id = ?", (record_id,))

    def get_replacement(self, record_id: int) -> sqlite3.Row | None:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT r.*, f.code, f.stage, f.name, f.cycle_days
                FROM replacements r
                JOIN filters f ON f.id = r.filter_id
                WHERE r.id = ?
                """,
                (record_id,),
            ).fetchone()

    def suggested_date_before(self, filter_id: int, replaced_on: date) -> date | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT r.replaced_on, f.cycle_days
                FROM replacements r
                JOIN filters f ON f.id = r.filter_id
                WHERE r.filter_id = ? AND r.replaced_on < ?
                ORDER BY r.replaced_on DESC
                LIMIT 1
                """,
                (filter_id, replaced_on.isoformat()),
            ).fetchone()
        if not row:
            return None
        return date.fromisoformat(row["replaced_on"]) + timedelta(
            days=int(row["cycle_days"])
        )

    def dashboard_states(self, today: date) -> list[FilterState]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    f.*,
                    (
                        SELECT MAX(r.replaced_on)
                        FROM replacements r
                        WHERE r.filter_id = f.id
                    ) AS last_replaced_on
                FROM filters f
                WHERE f.active = 1
                ORDER BY f.sort_order, f.id
                """
            ).fetchall()

        states: list[FilterState] = []
        for row in rows:
            last = (
                date.fromisoformat(row["last_replaced_on"])
                if row["last_replaced_on"]
                else None
            )
            cycle = int(row["cycle_days"])
            warning = int(row["warning_days"])
            if last is None:
                next_due = None
                remaining = None
                used = None
                progress = 0
                status = "unknown"
                status_label = "尚無紀錄"
                recommendation = "請先建立首次更換紀錄"
            else:
                next_due = last + timedelta(days=cycle)
                remaining = (next_due - today).days
                used = max(0, (today - last).days)
                progress = max(0, min(100, round(used / cycle * 100)))
                if remaining < 0:
                    status = "overdue"
                    status_label = "已逾期"
                    recommendation = f"已逾期 {abs(remaining)} 天，請儘速更換"
                elif remaining == 0:
                    status = "due"
                    status_label = "今天到期"
                    recommendation = "建議今天完成更換"
                elif remaining <= 3:
                    status = "urgent"
                    status_label = "即將到期"
                    recommendation = f"剩餘 {remaining} 天，請準備新濾心"
                elif remaining <= warning:
                    status = "soon"
                    status_label = f"{warning} 天內"
                    recommendation = f"剩餘 {remaining} 天，可安排採購與更換"
                else:
                    status = "normal"
                    status_label = "正常"
                    recommendation = "目前無需處理"

            states.append(
                FilterState(
                    id=int(row["id"]),
                    code=row["code"],
                    stage=row["stage"],
                    name=row["name"],
                    cycle_days=cycle,
                    warning_days=warning,
                    active=bool(row["active"]),
                    sort_order=int(row["sort_order"]),
                    last_replaced_on=last,
                    next_due_on=next_due,
                    days_remaining=remaining,
                    days_used=used,
                    progress_percent=progress,
                    status=status,
                    status_label=status_label,
                    recommendation=recommendation,
                )
            )
        return states

    def history_rows(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    r.id,
                    r.filter_id,
                    r.replaced_on,
                    r.recommended_on,
                    r.notes,
                    f.code,
                    f.stage,
                    f.name,
                    f.cycle_days,
                    f.sort_order
                FROM replacements r
                JOIN filters f ON f.id = r.filter_id
                ORDER BY f.sort_order, f.id, r.replaced_on, r.id
                """
            ).fetchall()

        result: list[dict[str, Any]] = []
        previous: dict[int, date] = {}
        for row in rows:
            current = date.fromisoformat(row["replaced_on"])
            prev = previous.get(int(row["filter_id"]))
            recommended = (
                date.fromisoformat(row["recommended_on"])
                if row["recommended_on"]
                else None
            )
            actual_days = (current - prev).days if prev else None
            cycle_diff = (
                actual_days - int(row["cycle_days"])
                if actual_days is not None
                else None
            )
            recommendation_diff = (
                (current - recommended).days if recommended else None
            )
            result.append(
                {
                    "sequence": 0,
                    "id": int(row["id"]),
                    "filter_id": int(row["filter_id"]),
                    "code": row["code"],
                    "stage": row["stage"],
                    "name": row["name"],
                    "replaced_on": current,
                    "previous_on": prev,
                    "actual_days": actual_days,
                    "cycle_days": int(row["cycle_days"]),
                    "cycle_diff": cycle_diff,
                    "recommended_on": recommended,
                    "recommendation_diff": recommendation_diff,
                    "notes": row["notes"],
                }
            )
            previous[int(row["filter_id"])] = current

        # Number records by global chronology, then return the newest first.
        result.sort(key=lambda item: (item["replaced_on"], item["id"]))
        for index, item in enumerate(result, start=1):
            item["sequence"] = index
        result.reverse()
        return result

    def counts(self, today: date) -> dict[str, int]:
        states = self.dashboard_states(today)
        return {
            "total": len(states),
            "overdue": sum(s.status == "overdue" for s in states),
            "due_soon": sum(s.status in {"soon", "urgent", "due"} for s in states),
            "normal": sum(s.status == "normal" for s in states),
        }

    def list_subscriptions(self) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    "SELECT * FROM push_subscriptions ORDER BY id"
                ).fetchall()
            )

    def upsert_subscription(
        self,
        *,
        endpoint: str,
        p256dh: str,
        auth: str,
        user_agent: str,
    ) -> int:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO push_subscriptions(
                    endpoint, p256dh, auth, user_agent, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(endpoint) DO UPDATE SET
                    p256dh = excluded.p256dh,
                    auth = excluded.auth,
                    user_agent = excluded.user_agent,
                    updated_at = excluded.updated_at
                """,
                (endpoint, p256dh, auth, user_agent, now, now),
            )
            row = conn.execute(
                "SELECT id FROM push_subscriptions WHERE endpoint = ?", (endpoint,)
            ).fetchone()
            return int(row["id"])

    def delete_subscription_by_endpoint(self, endpoint: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,)
            )

    def delete_subscription(self, subscription_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM push_subscriptions WHERE id = ?", (subscription_id,)
            )

    def reminder_was_sent(
        self,
        *,
        filter_id: int,
        subscription_id: int,
        due_date: date,
        reminder_kind: str,
    ) -> bool:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM reminder_logs
                WHERE filter_id = ? AND subscription_id = ?
                    AND due_date = ? AND reminder_kind = ?
                """,
                (
                    filter_id,
                    subscription_id,
                    due_date.isoformat(),
                    reminder_kind,
                ),
            ).fetchone()
            return row is not None

    def log_reminder(
        self,
        *,
        filter_id: int,
        subscription_id: int,
        due_date: date,
        reminder_kind: str,
    ) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO reminder_logs(
                    filter_id, subscription_id, due_date, reminder_kind, sent_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    filter_id,
                    subscription_id,
                    due_date.isoformat(),
                    reminder_kind,
                    now,
                ),
            )

    def export_payload(self) -> dict[str, Any]:
        with self.connect() as conn:
            filters = [dict(row) for row in conn.execute(
                "SELECT * FROM filters ORDER BY sort_order, id"
            ).fetchall()]
            replacements = [dict(row) for row in conn.execute(
                "SELECT * FROM replacements ORDER BY filter_id, replaced_on, id"
            ).fetchall()]
        return {
            "schema_version": SCHEMA_VERSION,
            "exported_at": utc_now_iso(),
            "filters": filters,
            "replacements": replacements,
        }


def parse_date(value: str | None) -> date | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    return date.fromisoformat(value)


def validate_positive_int(value: str | int, field_name: str, minimum: int = 1) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name}必須是整數") from exc
    if number < minimum:
        raise ValueError(f"{field_name}不得小於 {minimum}")
    return number
