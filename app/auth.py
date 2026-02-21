from functools import wraps

from flask import abort, redirect, request, session, url_for

from .models import User


def get_current_user() -> User | None:
    user_id = session.get("user_id")
    if not user_id:
        return None
    return User.query.get(user_id)


def login_user(user: User) -> None:
    session["user_id"] = user.id


def logout_user() -> None:
    session.pop("user_id", None)


def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if get_current_user() is None:
            return redirect(url_for("web.login_page", next=request.path))
        return view_func(*args, **kwargs)

    return wrapped


def leader_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if user is None:
            return redirect(url_for("web.login_page", next=request.path))
        if user.role != "worship_leader":
            abort(403)
        return view_func(*args, **kwargs)

    return wrapped
