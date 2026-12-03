from __future__ import annotations

import atexit
import csv
import hmac
import io
import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from collections import defaultdict
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import urlparse

try:
    from dotenv import load_dotenv
except ImportError:  # The application still starts when env variables are set directly.
    def load_dotenv(*args, **kwargs):  # type: ignore[no-redef]
        return False

from flask import (
    Flask,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)

from database import Database, parse_date, validate_positive_int
from notifications import (
    ensure_vapid_keys,
    run_reminder_check,
    send_test_push,
)


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def ensure_secret_key(instance_dir: Path) -> str:
    configured = os.getenv("SECRET_KEY", "").strip()
    if configured:
        return configured
    instance_dir.mkdir(parents=True, exist_ok=True)
    path = instance_dir / "secret_key.txt"
    if not path.exists():
        path.write_text(secrets.token_urlsafe(48), encoding="ascii")
    return path.read_text(encoding="ascii").strip()


def create_app(*, start_scheduler: bool = False) -> Flask:
    app = Flask(__name__, instance_path=str(BASE_DIR / "instance"))
    app.config.update(
        SECRET_KEY=ensure_secret_key(Path(app.instance_path)),
        PERMANENT_SESSION_LIFETIME=timedelta(
            days=int(os.getenv("SESSION_DAYS", "30"))
        ),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=env_bool("COOKIE_SECURE", False),
        MAX_CONTENT_LENGTH=256 * 1024,
    )

    # 若掛在 Cloudflare Tunnel / Nginx 後方，於 .env 設定 TRUST_PROXY=true
    if env_bool("TRUST_PROXY", False):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    timezone_name = os.getenv("TIMEZONE", "Asia/Taipei")
    try:
        tz = ZoneInfo(timezone_name)
    except Exception as exc:
        raise RuntimeError(f"無效的 TIMEZONE：{timezone_name}") from exc

    data_dir = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
    db = Database(data_dir / "filter_manager.db", BASE_DIR / "data" / "seed_history.json")
    db.initialize()
    private_key_path, public_vapid_key = ensure_vapid_keys(app.instance_path)

    app.extensions["filter_db"] = db
    app.extensions["filter_timezone"] = tz
    app.extensions["vapid_private_key_path"] = private_key_path
    app.extensions["vapid_public_key"] = public_vapid_key
    app.extensions["vapid_subject"] = os.getenv(
        "VAPID_SUBJECT", "mailto:filter-manager@example.com"
    )

    auth_enabled = env_bool("AUTH_ENABLED", False)
    app_username = os.getenv("APP_USERNAME", "").strip()
    app_password_hash = os.getenv("APP_PASSWORD_HASH", "").strip()
    app_password_plain = os.getenv("APP_PASSWORD", "")

    demo_enabled = env_bool("DEMO_ENABLED", False)
    demo_username = os.getenv("DEMO_USERNAME", "demo").strip()
    demo_password = os.getenv("DEMO_PASSWORD", "demo1234")

    if auth_enabled and not (app_password_hash or app_password_plain):
        raise RuntimeError(
            "AUTH_ENABLED=true 時必須設定 APP_PASSWORD_HASH（或 APP_PASSWORD）"
        )

    login_attempts: dict[str, list[float]] = defaultdict(list)
    login_lock = threading.Lock()
    MAX_LOGIN_ATTEMPTS = int(os.getenv("LOGIN_MAX_ATTEMPTS", "5"))
    LOGIN_WINDOW_SECONDS = int(os.getenv("LOGIN_WINDOW_SECONDS", "900"))

    def get_client_ip() -> str:
        cf_ip = request.headers.get("CF-Connecting-IP", "").strip()
        if cf_ip and env_bool("TRUST_PROXY", False):
            return cf_ip
        return request.remote_addr or "unknown"

    def is_rate_limited(ip: str) -> bool:
        now = time.monotonic()
        with login_lock:
            recent = [t for t in login_attempts[ip] if now - t < LOGIN_WINDOW_SECONDS]
            login_attempts[ip] = recent
            return len(recent) >= MAX_LOGIN_ATTEMPTS

    def record_failed_login(ip: str) -> None:
        with login_lock:
            login_attempts[ip].append(time.monotonic())

    def clear_failed_logins(ip: str) -> None:
        with login_lock:
            login_attempts.pop(ip, None)

    def verify_credentials(username: str, password: str) -> bool:
        if app_username and not hmac.compare_digest(username.strip(), app_username):
            return False
        if app_password_hash:
            return check_password_hash(app_password_hash, password)
        return hmac.compare_digest(password, app_password_plain)

    def verify_demo_credentials(username: str, password: str) -> bool:
        if not demo_enabled:
            return False
        return (
            hmac.compare_digest(username.strip(), demo_username)
            and hmac.compare_digest(password, demo_password)
        )

    def is_demo_user() -> bool:
        return session.get("role") == "demo"

    def local_today() -> date:
        return datetime.now(tz).date()

    def csrf_token() -> str:
        token = session.get("csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["csrf_token"] = token
        return token

    def safe_local_path(value: str | None, fallback: str) -> str:
        value = (value or "").strip()
        if (
            value.startswith("/")
            and not value.startswith("//")
            and "\\" not in value
            and "\r" not in value
            and "\n" not in value
        ):
            return value
        return fallback

    def is_public_endpoint(endpoint: str | None) -> bool:
        return endpoint in {
            "static",
            "manifest",
            "service_worker",
            "health",
            "login",
            "login_post",
            "demo_login",
        }

    @app.before_request
    def enforce_auth_and_csrf():
        endpoint = request.endpoint
        if auth_enabled and not is_public_endpoint(endpoint):
            if not session.get("authenticated"):
                if request.path.startswith("/api/"):
                    return jsonify({"error": "未登入或登入已逾時"}), 401
                return redirect(url_for("login", next=request.full_path))

        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            supplied = request.form.get("_csrf") or request.headers.get("X-CSRF-Token")
            expected = session.get("csrf_token")
            if not supplied or not expected or not hmac.compare_digest(supplied, expected):
                abort(400, description="CSRF 驗證失敗，請重新整理頁面後再試。")

        # Demo 帳號唯讀防護：擋下所有增刪改與備份下載
        if is_demo_user():
            if request.method in {"POST", "PUT", "PATCH", "DELETE"} and endpoint not in {
                "logout",
                "login_post",
                "demo_login",
            }:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Demo 模式僅供瀏覽，無法執行此操作。"}), 403
                flash("目前為 Demo 唯讀模式，僅供瀏覽，無法新增、修改或刪除資料。", "error")
                ref_path = urlparse(request.referrer or "").path
                return redirect(safe_local_path(ref_path, url_for("dashboard")))

            if endpoint == "export_backup_json":
                flash("Demo 模式不開放下載系統備份檔。", "error")
                return redirect(url_for("settings"))

        return None

    @app.after_request
    def security_headers(response: Response) -> Response:
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; worker-src 'self'; "
            "manifest-src 'self'; object-src 'none'; base-uri 'self'; "
            "frame-ancestors 'none'",
        )
        if request.endpoint not in {"static", "manifest", "service_worker"}:
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.context_processor
    def inject_globals():
        return {
            "csrf_token": csrf_token,
            "auth_enabled": auth_enabled,
            "demo_enabled": demo_enabled,
            "is_demo": is_demo_user(),
            "current_username": session.get("username"),
            "today": local_today(),
            "app_version": "1.0.0",
        }

    @app.template_filter("date_zh")
    def format_date_zh(value):
        if value is None:
            return "—"
        if isinstance(value, str):
            value = date.fromisoformat(value)
        return value.strftime("%Y-%m-%d")

    @app.template_filter("signed_days")
    def signed_days(value):
        if value is None:
            return "—"
        value = int(value)
        return f"+{value}" if value > 0 else str(value)

    @app.get("/login")
    def login():
        if not auth_enabled or session.get("authenticated"):
            return redirect(url_for("dashboard"))
        csrf_token()
        return render_template(
            "login.html", require_username=bool(app_username or demo_enabled)
        )

    @app.post("/login")
    def login_post():
        if not auth_enabled:
            return redirect(url_for("dashboard"))

        client_ip = get_client_ip()
        if is_rate_limited(client_ip):
            flash("嘗試次數過多，請 15 分鐘後再試。", "error")
            return render_template(
                "login.html", require_username=bool(app_username or demo_enabled)
            ), 429

        username = request.form.get("username", "")
        password = request.form.get("password", "")

        if verify_credentials(username, password):
            clear_failed_logins(client_ip)
            session.clear()
            session["authenticated"] = True
            session["role"] = "admin"
            session["username"] = app_username or "admin"
            session.permanent = request.form.get("remember") == "1"
            csrf_token()
            flash("已登入濾心管理系統。", "success")
            next_url = safe_local_path(
                request.args.get("next") or request.form.get("next"),
                url_for("dashboard"),
            )
            return redirect(next_url)

        if verify_demo_credentials(username, password):
            clear_failed_logins(client_ip)
            session.clear()
            session["authenticated"] = True
            session["role"] = "demo"
            session["username"] = demo_username
            session.permanent = False
            csrf_token()
            flash("已登入 Demo 唯讀模式，僅供瀏覽，無法變更資料。", "success")
            return redirect(url_for("dashboard"))

        record_failed_login(client_ip)
        logger.warning("Failed login attempt from %s", client_ip)
        flash("帳號或密碼錯誤。", "error")
        return render_template(
            "login.html", require_username=bool(app_username or demo_enabled)
        ), 401

    @app.post("/demo-login")
    def demo_login():
        if not demo_enabled:
            abort(404)
        session.clear()
        session["authenticated"] = True
        session["role"] = "demo"
        session["username"] = demo_username
        session.permanent = False
        csrf_token()
        flash("已登入 Demo 唯讀模式，僅供瀏覽，無法變更資料。", "success")
        return redirect(url_for("dashboard"))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    def dashboard():
        today_value = local_today()
        states = db.dashboard_states(today_value)
        counts = {
            "total": len(states),
            "overdue": sum(item.status == "overdue" for item in states),
            "due_soon": sum(
                item.status in {"soon", "urgent", "due"} for item in states
            ),
            "normal": sum(item.status == "normal" for item in states),
        }
        history = db.history_rows()[:6]
        return render_template(
            "dashboard.html",
            states=states,
            counts=counts,
            history=history,
            local_today=today_value,
        )

    @app.get("/history")
    def history():
        return render_template(
            "history.html",
            rows=db.history_rows(),
            filters=db.list_filters(include_inactive=True),
        )

    @app.get("/settings")
    def settings():
        subscriptions = db.list_subscriptions()
        return render_template(
            "settings.html",
            filters=db.list_filters(include_inactive=True),
            subscription_count=len(subscriptions),
            public_vapid_key=public_vapid_key,
            reminder_hour=int(os.getenv("REMINDER_HOUR", "9")),
            reminder_minute=int(os.getenv("REMINDER_MINUTE", "0")),
            timezone_name=timezone_name,
            scheduler_enabled=env_bool("SCHEDULER_ENABLED", True),
        )

    @app.post("/replacements")
    def add_replacement():
        try:
            filter_id = validate_positive_int(request.form.get("filter_id", ""), "濾心")
            filter_row = db.get_filter(filter_id)
            if filter_row is None:
                raise ValueError("找不到指定濾心")
            replaced_on = parse_date(request.form.get("replaced_on"))
            if replaced_on is None:
                raise ValueError("請輸入更換日期")
            recommended_on = parse_date(request.form.get("recommended_on"))
            if recommended_on is None:
                recommended_on = db.suggested_date_before(filter_id, replaced_on)
            notes = request.form.get("notes", "")[:500]
            db.add_replacement(
                filter_id=filter_id,
                replaced_on=replaced_on,
                recommended_on=recommended_on,
                notes=notes,
            )
            flash(
                f"已新增 {filter_row['stage']} {filter_row['name']} 的更換紀錄。",
                "success",
            )
        except sqlite3.IntegrityError:
            flash("同一濾心在該日期已有紀錄，請檢查日期。", "error")
        except (ValueError, TypeError) as exc:
            flash(str(exc), "error")
        return redirect(
            safe_local_path(request.form.get("return_to"), url_for("dashboard"))
        )

    @app.post("/replacements/<int:record_id>/update")
    def update_replacement(record_id: int):
        try:
            if db.get_replacement(record_id) is None:
                abort(404)
            filter_id = validate_positive_int(request.form.get("filter_id", ""), "濾心")
            if db.get_filter(filter_id) is None:
                raise ValueError("找不到指定濾心")
            replaced_on = parse_date(request.form.get("replaced_on"))
            if replaced_on is None:
                raise ValueError("請輸入更換日期")
            recommended_on = parse_date(request.form.get("recommended_on"))
            notes = request.form.get("notes", "")[:500]
            db.update_replacement(
                record_id,
                filter_id=filter_id,
                replaced_on=replaced_on,
                recommended_on=recommended_on,
                notes=notes,
            )
            flash("歷史更換紀錄已更新。", "success")
        except sqlite3.IntegrityError:
            flash("同一濾心在該日期已有紀錄，請檢查日期。", "error")
        except (ValueError, TypeError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("history"))

    @app.post("/replacements/<int:record_id>/delete")
    def delete_replacement(record_id: int):
        if db.get_replacement(record_id) is None:
            abort(404)
        db.delete_replacement(record_id)
        flash("歷史更換紀錄已刪除。", "success")
        return redirect(url_for("history"))

    @app.post("/filters")
    def add_filter():
        try:
            code = request.form.get("code", "").strip().upper()
            stage = request.form.get("stage", "").strip()
            name = request.form.get("name", "").strip()
            if not code or not stage or not name:
                raise ValueError("濾心代碼、道次與名稱皆為必填")
            cycle_days = validate_positive_int(
                request.form.get("cycle_days", ""), "更換週期"
            )
            warning_days = validate_positive_int(
                request.form.get("warning_days", "14"), "提前提醒天數", minimum=0
            )
            sort_order = int(request.form.get("sort_order", "0") or 0)
            db.add_filter(
                code=code,
                stage=stage,
                name=name,
                cycle_days=cycle_days,
                warning_days=warning_days,
                sort_order=sort_order,
            )
            flash("已新增濾心設定。", "success")
        except sqlite3.IntegrityError:
            flash("濾心代碼已存在。", "error")
        except (ValueError, TypeError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("settings"))

    @app.post("/filters/<int:filter_id>/update")
    def update_filter(filter_id: int):
        if db.get_filter(filter_id) is None:
            abort(404)
        try:
            code = request.form.get("code", "").strip().upper()
            stage = request.form.get("stage", "").strip()
            name = request.form.get("name", "").strip()
            if not code or not stage or not name:
                raise ValueError("濾心代碼、道次與名稱皆為必填")
            cycle_days = validate_positive_int(
                request.form.get("cycle_days", ""), "更換週期"
            )
            warning_days = validate_positive_int(
                request.form.get("warning_days", "14"), "提前提醒天數", minimum=0
            )
            sort_order = int(request.form.get("sort_order", "0") or 0)
            active = request.form.get("active") == "1"
            db.update_filter(
                filter_id,
                code=code,
                stage=stage,
                name=name,
                cycle_days=cycle_days,
                warning_days=warning_days,
                active=active,
                sort_order=sort_order,
            )
            flash("濾心設定已更新，下一次更換日會依新週期重算。", "success")
        except sqlite3.IntegrityError:
            flash("濾心代碼已存在。", "error")
        except (ValueError, TypeError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("settings"))

    @app.get("/api/replacement-suggestion")
    def replacement_suggestion():
        try:
            filter_id = validate_positive_int(request.args.get("filter_id", ""), "濾心")
            replaced_on = parse_date(request.args.get("replaced_on"))
            if replaced_on is None:
                raise ValueError("缺少更換日期")
            suggestion = db.suggested_date_before(filter_id, replaced_on)
            return jsonify(
                {"recommended_on": suggestion.isoformat() if suggestion else None}
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.get("/api/push/public-key")
    def push_public_key():
        return jsonify({"public_key": public_vapid_key})

    @app.post("/api/push/subscribe")
    def push_subscribe():
        payload = request.get_json(silent=True) or {}
        endpoint = str(payload.get("endpoint", "")).strip()
        keys = payload.get("keys") or {}
        p256dh = str(keys.get("p256dh", "")).strip()
        auth = str(keys.get("auth", "")).strip()
        if not endpoint or not p256dh or not auth:
            return jsonify({"error": "推播訂閱資料不完整"}), 400
        subscription_id = db.upsert_subscription(
            endpoint=endpoint,
            p256dh=p256dh,
            auth=auth,
            user_agent=request.headers.get("User-Agent", "")[:500],
        )
        return jsonify({"ok": True, "subscription_id": subscription_id})

    @app.post("/api/push/unsubscribe")
    def push_unsubscribe():
        payload = request.get_json(silent=True) or {}
        endpoint = str(payload.get("endpoint", "")).strip()
        if endpoint:
            db.delete_subscription_by_endpoint(endpoint)
        return jsonify({"ok": True})

    @app.post("/api/push/test")
    def push_test():
        result = send_test_push(
            db,
            private_key_path=private_key_path,
            vapid_subject=app.extensions["vapid_subject"],
        )
        code = 200 if not result.errors else 503
        return (
            jsonify(
                {
                    "attempted": result.attempted,
                    "sent": result.sent,
                    "removed": result.removed,
                    "errors": result.errors,
                }
            ),
            code,
        )

    @app.post("/api/reminders/run")
    def reminders_run():
        result = run_reminder_check(
            db,
            today=local_today(),
            private_key_path=private_key_path,
            vapid_subject=app.extensions["vapid_subject"],
        )
        code = 200 if not result.errors else 503
        return (
            jsonify(
                {
                    "attempted": result.attempted,
                    "sent": result.sent,
                    "removed": result.removed,
                    "errors": result.errors,
                }
            ),
            code,
        )

    @app.get("/export/history.csv")
    def export_history_csv():
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "編號",
                "濾心代碼",
                "道次",
                "濾心名稱",
                "更換日期",
                "前次更換日",
                "實際使用天數",
                "標準週期(天)",
                "與標準週期差異(天)",
                "原表建議日期",
                "與原建議差異(天)",
                "備註",
            ]
        )
        rows = list(reversed(db.history_rows()))
        for row in rows:
            writer.writerow(
                [
                    row["sequence"],
                    row["code"],
                    row["stage"],
                    row["name"],
                    row["replaced_on"].isoformat(),
                    row["previous_on"].isoformat() if row["previous_on"] else "",
                    row["actual_days"] if row["actual_days"] is not None else "",
                    row["cycle_days"],
                    row["cycle_diff"] if row["cycle_diff"] is not None else "",
                    row["recommended_on"].isoformat()
                    if row["recommended_on"]
                    else "",
                    row["recommendation_diff"]
                    if row["recommendation_diff"] is not None
                    else "",
                    row["notes"],
                ]
            )
        content = "\ufeff" + output.getvalue()
        return Response(
            content,
            mimetype="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": "attachment; filename=filter-history.csv"
            },
        )

    @app.get("/export/backup.json")
    def export_backup_json():
        content = json.dumps(db.export_payload(), ensure_ascii=False, indent=2)
        return Response(
            content,
            mimetype="application/json; charset=utf-8",
            headers={
                "Content-Disposition": "attachment; filename=filter-manager-backup.json"
            },
        )

    @app.get("/manifest.webmanifest")
    def manifest():
        return send_from_directory(
            BASE_DIR / "static", "manifest.webmanifest", mimetype="application/manifest+json"
        )

    @app.get("/service-worker.js")
    def service_worker():
        response = send_from_directory(
            BASE_DIR / "static", "service-worker.js", mimetype="application/javascript"
        )
        response.headers["Service-Worker-Allowed"] = "/"
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/health")
    def health():
        return jsonify({"status": "ok", "date": local_today().isoformat()})

    @app.errorhandler(400)
    def bad_request(error):
        return render_template("error.html", code=400, message=str(error.description)), 400

    @app.errorhandler(404)
    def not_found(error):
        return render_template("error.html", code=404, message="找不到指定頁面。"), 404

    @app.errorhandler(500)
    def server_error(error):
        logger.exception("Unhandled server error", exc_info=error)
        return render_template(
            "error.html", code=500, message="系統發生錯誤，請查看伺服器紀錄。"
        ), 500

    if start_scheduler and env_bool("SCHEDULER_ENABLED", True):
        start_reminder_scheduler(app)

    return app


def start_reminder_scheduler(app: Flask) -> None:
    if app.extensions.get("reminder_scheduler") is not None:
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
    except ImportError as exc:
        raise RuntimeError(
            "尚未安裝 APScheduler；請先執行 pip install -r requirements.txt"
        ) from exc

    tz = app.extensions["filter_timezone"]
    db: Database = app.extensions["filter_db"]
    private_key_path: Path = app.extensions["vapid_private_key_path"]
    vapid_subject: str = app.extensions["vapid_subject"]
    hour = int(os.getenv("REMINDER_HOUR", "9"))
    minute = int(os.getenv("REMINDER_MINUTE", "0"))

    scheduler = BackgroundScheduler(timezone=tz, daemon=True)

    def check_job() -> None:
        today_value = datetime.now(tz).date()
        result = run_reminder_check(
            db,
            today=today_value,
            private_key_path=private_key_path,
            vapid_subject=vapid_subject,
        )
        logger.info(
            "Reminder check complete: attempted=%s sent=%s removed=%s errors=%s",
            result.attempted,
            result.sent,
            result.removed,
            len(result.errors),
        )

    scheduler.add_job(
        check_job,
        trigger="cron",
        hour=hour,
        minute=minute,
        id="daily-filter-reminders",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=60 * 60 * 6,
    )
    scheduler.add_job(
        check_job,
        trigger="date",
        run_date=datetime.now(tz) + timedelta(seconds=8),
        id="startup-filter-reminder-check",
        replace_existing=True,
    )
    scheduler.start()
    app.extensions["reminder_scheduler"] = scheduler
    atexit.register(lambda: scheduler.shutdown(wait=False) if scheduler.running else None)
    logger.info(
        "Reminder scheduler started at %02d:%02d (%s)", hour, minute, tz
    )


app = create_app(start_scheduler=False)


if __name__ == "__main__":
    start_reminder_scheduler(app)
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    try:
        from waitress import serve
    except ImportError:
        logger.warning("Waitress not installed; using Flask development server.")
        app.run(host=host, port=port, debug=False, use_reloader=False)
    else:
        logger.info("Starting Filter Manager on http://%s:%s", host, port)
        serve(app, host=host, port=port, threads=4)
