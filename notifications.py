from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from database import Database, FilterState

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PushResult:
    attempted: int
    sent: int
    removed: int
    errors: list[str]


@dataclass(frozen=True)
class ReminderDecision:
    kind: str
    title: str
    body: str


def _b64url_without_padding(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def ensure_vapid_keys(instance_dir: str | Path) -> tuple[Path, str]:
    """Create one VAPID P-256 keypair and return private-key path/public key."""
    instance_path = Path(instance_dir)
    instance_path.mkdir(parents=True, exist_ok=True)
    private_path = instance_path / "vapid_private.pem"
    public_path = instance_path / "vapid_public.txt"

    if not private_path.exists():
        private_key = ec.generate_private_key(ec.SECP256R1())
        private_path.write_bytes(
            private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
    else:
        private_key = serialization.load_pem_private_key(
            private_path.read_bytes(), password=None
        )

    if not isinstance(private_key, ec.EllipticCurvePrivateKey):
        raise RuntimeError("VAPID 私鑰格式錯誤")

    public_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    public_key = _b64url_without_padding(public_bytes)
    public_path.write_text(public_key, encoding="ascii")
    return private_path, public_key


def decide_reminder(state: FilterState) -> ReminderDecision | None:
    if state.next_due_on is None or state.days_remaining is None:
        return None

    filter_name = f"{state.stage} {state.name}"
    remaining = state.days_remaining

    if remaining < 0:
        overdue_days = abs(remaining)
        # A new weekly bucket is created every seven overdue days. The first
        # check after the server starts still sends immediately.
        bucket = overdue_days // 7
        return ReminderDecision(
            kind=f"overdue-week-{bucket}",
            title=f"濾心已逾期：{filter_name}",
            body=(
                f"原定 {state.next_due_on.isoformat()} 更換，"
                f"目前已逾期 {overdue_days} 天，請儘速處理。"
            ),
        )
    if remaining == 0:
        return ReminderDecision(
            kind="due",
            title=f"今天應更換濾心：{filter_name}",
            body=f"更換期限為今天（{state.next_due_on.isoformat()}）。",
        )
    if remaining <= 3:
        return ReminderDecision(
            kind="urgent",
            title=f"濾心即將到期：{filter_name}",
            body=(
                f"預計 {state.next_due_on.isoformat()} 更換，"
                f"只剩 {remaining} 天。"
            ),
        )
    if remaining <= state.warning_days:
        return ReminderDecision(
            kind="soon",
            title=f"請準備更換濾心：{filter_name}",
            body=(
                f"預計 {state.next_due_on.isoformat()} 更換，"
                f"剩餘 {remaining} 天。"
            ),
        )
    return None


def _send_one(
    *,
    subscription: dict[str, Any],
    payload: dict[str, Any],
    private_key_path: Path,
    vapid_subject: str,
) -> None:
    try:
        from pywebpush import webpush
    except ImportError as exc:
        raise RuntimeError(
            "尚未安裝 pywebpush；請先執行 pip install -r requirements.txt"
        ) from exc

    webpush(
        subscription_info=subscription,
        data=json.dumps(payload, ensure_ascii=False),
        vapid_private_key=str(private_key_path),
        vapid_claims={"sub": vapid_subject},
        ttl=60 * 60 * 24,
        timeout=15,
    )


def send_test_push(
    db: Database,
    *,
    private_key_path: Path,
    vapid_subject: str,
) -> PushResult:
    subscriptions = db.list_subscriptions()
    attempted = len(subscriptions)
    sent = 0
    removed = 0
    errors: list[str] = []
    payload = {
        "title": "濾心管家測試通知",
        "body": "推播設定完成。之後系統會在濾心接近更換日時提醒您。",
        "url": "/settings",
        "tag": "filter-manager-test",
    }

    for row in subscriptions:
        subscription = {
            "endpoint": row["endpoint"],
            "keys": {"p256dh": row["p256dh"], "auth": row["auth"]},
        }
        try:
            _send_one(
                subscription=subscription,
                payload=payload,
                private_key_path=private_key_path,
                vapid_subject=vapid_subject,
            )
            sent += 1
        except Exception as exc:  # Network/library errors are reported to UI.
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code in {404, 410}:
                db.delete_subscription(int(row["id"]))
                removed += 1
            else:
                errors.append(str(exc))
                logger.exception("Test push failed for subscription %s", row["id"])

    return PushResult(attempted, sent, removed, errors)


def run_reminder_check(
    db: Database,
    *,
    today: date,
    private_key_path: Path,
    vapid_subject: str,
) -> PushResult:
    subscriptions = db.list_subscriptions()
    if not subscriptions:
        return PushResult(attempted=0, sent=0, removed=0, errors=[])

    states = db.dashboard_states(today)
    attempted = 0
    sent = 0
    removed = 0
    errors: list[str] = []

    for state in states:
        decision = decide_reminder(state)
        if decision is None or state.next_due_on is None:
            continue

        for sub in subscriptions:
            sub_id = int(sub["id"])
            if db.reminder_was_sent(
                filter_id=state.id,
                subscription_id=sub_id,
                due_date=state.next_due_on,
                reminder_kind=decision.kind,
            ):
                continue

            attempted += 1
            payload = {
                "title": decision.title,
                "body": decision.body,
                "url": "/",
                "tag": f"filter-{state.id}-{state.next_due_on.isoformat()}",
                "data": {
                    "filter_id": state.id,
                    "due_date": state.next_due_on.isoformat(),
                    "kind": decision.kind,
                },
            }
            subscription = {
                "endpoint": sub["endpoint"],
                "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]},
            }
            try:
                _send_one(
                    subscription=subscription,
                    payload=payload,
                    private_key_path=private_key_path,
                    vapid_subject=vapid_subject,
                )
                db.log_reminder(
                    filter_id=state.id,
                    subscription_id=sub_id,
                    due_date=state.next_due_on,
                    reminder_kind=decision.kind,
                )
                sent += 1
            except Exception as exc:
                status_code = getattr(
                    getattr(exc, "response", None), "status_code", None
                )
                if status_code in {404, 410}:
                    db.delete_subscription(sub_id)
                    removed += 1
                else:
                    errors.append(f"{state.code}: {exc}")
                    logger.exception(
                        "Reminder push failed: filter=%s subscription=%s",
                        state.code,
                        sub_id,
                    )

    return PushResult(attempted, sent, removed, errors)
