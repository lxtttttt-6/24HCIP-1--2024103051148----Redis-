import atexit

from flask import Flask, g, jsonify, redirect, render_template, request, url_for

from .config import settings
from .extensions import ping_mysql, ping_redis
from .routes.api import bp as api_bp
from .routes.pages import bp as pages_bp
from .services import auth_service
from .services.archive_service import ArchiveWorker
from .services.errors import ServiceError

PUBLIC_ENDPOINTS = {
    "pages.login",
    "api.login",
    "api.status",
    "health",
    "static",
}


def create_app() -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.json.ensure_ascii = False
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024

    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp)

    @app.before_request
    def load_session():
        g.token = request.cookies.get(settings.COOKIE_NAME)
        g.nickname = None
        if request.endpoint in PUBLIC_ENDPOINTS or request.path.startswith("/static/"):
            return None
        g.nickname = auth_service.resolve_session(g.token)
        return None

    @app.after_request
    def no_store(response):
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    @app.get("/health")
    def health():
        return jsonify({"ok": True, "mysql": ping_mysql(), "redis": ping_redis()})

    @app.errorhandler(ServiceError)
    def handle_service_error(exc: ServiceError):
        payload = {"ok": False, "code": exc.code, "message": exc.message, **exc.extra}
        return jsonify(payload), exc.status

    @app.errorhandler(404)
    def not_found(_exc):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "code": "not_found", "message": "接口不存在"}), 404
        return render_template("error.html", code=404, message="页面不存在"), 404

    @app.errorhandler(405)
    def method_not_allowed(_exc):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "code": "method_not_allowed", "message": "请求方法不允许"}), 405
        return redirect(url_for("pages.index"))

    @app.errorhandler(500)
    def server_error(_exc):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "code": "server_error", "message": "服务器内部错误"}), 500
        return render_template("error.html", code=500, message="服务器内部错误"), 500

    if settings.START_ARCHIVE_WORKER:
        worker = ArchiveWorker()
        worker.start()
        app.extensions["archive_worker"] = worker
        atexit.register(worker.stop)
    else:
        app.extensions["archive_worker"] = None

    return app
