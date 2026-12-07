from flask import Blueprint, g, redirect, render_template, request, url_for

from ..config import settings
from ..services import auth_service

bp = Blueprint("pages", __name__)


@bp.get("/")
def index():
    if getattr(g, "nickname", None):
        return redirect(url_for("pages.chat"))
    return redirect(url_for("pages.login"))


@bp.get("/login")
def login():
    if getattr(g, "nickname", None):
        return redirect(url_for("pages.chat"))
    return render_template("login.html", max_nickname=settings.MAX_NICKNAME)


@bp.get("/chat")
def chat():
    if not getattr(g, "nickname", None):
        return redirect(url_for("pages.login", next=request.path))
    return render_template(
        "chat.html",
        nickname=g.nickname,
        max_content=settings.MAX_CONTENT,
        dup_window=settings.DUP_WINDOW,
    )


@bp.get("/history")
def history():
    if not getattr(g, "nickname", None):
        return redirect(url_for("pages.login", next=request.path))
    return render_template(
        "history.html",
        nickname=g.nickname,
        page_size=settings.PAGE_SIZE,
    )


@bp.get("/logout")
def logout_page():
    # 页面只提供登出入口，实际清理通过 POST /api/logout 完成
    return redirect(url_for("pages.chat"))


@bp.get("/online")
def online_page():
    if not getattr(g, "nickname", None):
        return redirect(url_for("pages.login"))
    return {
        **auth_service.online_users(),
        "nickname": g.nickname,
    }
