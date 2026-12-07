from flask import Blueprint, current_app, g, jsonify, request

from ..config import settings
from ..extensions import get_redis, ping_mysql, ping_redis
from ..services import auth_service, chat_service, keys
from ..services.errors import ServiceError

bp = Blueprint("api", __name__, url_prefix="/api")


def _client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def _nickname() -> str:
    nickname = getattr(g, "nickname", None)
    if not nickname:
        raise ServiceError("unauthorized", "登录已过期，请重新登录", 401)
    return nickname


def _json_body() -> dict:
    return request.get_json(silent=True) or request.form.to_dict() or {}


@bp.post("/login")
def login():
    data = _json_body()
    result = auth_service.login(data.get("nickname", ""), _client_ip())
    response = jsonify(
        {
            "ok": True,
            "nickname": result["nickname"],
            "degraded": result["degraded"],
            "warning": result["warning"],
            "expires_in": result["expires_in"],
        }
    )
    response.set_cookie(
        settings.COOKIE_NAME,
        result["token"],
        max_age=settings.SESSION_TTL,
        httponly=True,
        samesite="Lax",
        secure=settings.COOKIE_SECURE,
        path="/",
    )
    return response


@bp.post("/logout")
def logout():
    token = request.cookies.get(settings.COOKIE_NAME)
    auth_service.logout(token, _client_ip())
    response = jsonify({"ok": True})
    response.delete_cookie(settings.COOKIE_NAME, path="/")
    return response


@bp.get("/messages")
def list_messages():
    _nickname()
    return jsonify({"ok": True, "messages": chat_service.recent_messages(20)})


@bp.post("/messages")
def create_message():
    nickname = _nickname()
    data = _json_body()
    message = chat_service.send_message(nickname, data.get("content", ""))
    return jsonify({"ok": True, "message": message}), 201


@bp.get("/history")
def history():
    _nickname()
    before_id = request.args.get("before_id", type=int)
    limit = request.args.get("limit", default=settings.PAGE_SIZE, type=int)
    return jsonify({"ok": True, **chat_service.history(before_id, limit)})


@bp.get("/online")
def online():
    _nickname()
    return jsonify({"ok": True, **auth_service.online_users()})


@bp.post("/heartbeat")
def heartbeat():
    nickname = _nickname()
    return jsonify({"ok": True, **auth_service.heartbeat(nickname)})


@bp.get("/status")
def status():
    mysql_ok = ping_mysql()
    redis_ok = ping_redis()
    pending = processing = None
    try:
        r = get_redis()
        pending = int(r.llen(keys.PENDING))
        processing = int(r.llen(keys.PROCESSING))
    except Exception:
        pass
    worker = current_app.extensions.get("archive_worker")
    return jsonify(
        {
            "ok": True,
            "mysql": mysql_ok,
            "redis": redis_ok,
            "degraded": not mysql_ok,
            "banner": None
            if mysql_ok
            else "MySQL 暂不可用：消息已暂存 Redis，恢复后自动归档；历史消息暂不可查",
            "archive_pending": pending,
            "archive_processing": processing,
            "archive_worker": worker.snapshot() if worker else None,
        }
    )
