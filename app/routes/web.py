from datetime import datetime
from io import BytesIO

from flask import Blueprint, redirect, render_template, request, send_file, url_for
from sqlalchemy import func

from ..auth import get_current_user, leader_required, login_required, login_user, logout_user
from ..extensions import db
from ..models import SetSong, Song, SongTheme, User, WorshipSet
from ..utils.chords import transpose_lead_sheet
from ..utils.exporters import set_to_pdf_bytes, set_to_phone_preview_pages

web_bp = Blueprint("web", __name__)
DUPLICATE_TITLE_HINT = (
    "Song title already exists. If this is another version, add more text "
    "in the title (example: 'Way Maker (Youth Version)')."
)
KEY_OPTIONS = [
    "C",
    "C#",
    "Db",
    "D",
    "D#",
    "Eb",
    "E",
    "F",
    "F#",
    "Gb",
    "G",
    "G#",
    "Ab",
    "A",
    "A#",
    "Bb",
    "B",
]


def _normalize_title(title: str) -> str:
    return (title or "").strip().lower()


def _title_exists(title: str, exclude_song_id: int | None = None) -> bool:
    normalized = _normalize_title(title)
    if not normalized:
        return False
    query = Song.query.filter(func.lower(func.trim(Song.title)) == normalized)
    if exclude_song_id is not None:
        query = query.filter(Song.id != exclude_song_id)
    return db.session.query(query.exists()).scalar()


def _parse_service_date(value: str | None):
    if value:
        return datetime.strptime(value, "%Y-%m-%d").date()
    return None


def _set_song_themes(song: Song, themes_raw: str) -> None:
    theme_names = [t.strip() for t in (themes_raw or "").split(",") if t.strip()]
    song.themes.clear()
    for theme_name in theme_names:
        theme = SongTheme.query.filter_by(name=theme_name).first()
        if not theme:
            theme = SongTheme(name=theme_name)
            db.session.add(theme)
        song.themes.append(theme)


def _safe_next_url(default_endpoint: str = "web.song_list_page") -> str:
    target = request.args.get("next") or request.form.get("next")
    if target and target.startswith("/"):
        return target
    return url_for(default_endpoint)


def _has_configured_auth_users() -> bool:
    return User.query.filter(User.password_hash.isnot(None)).first() is not None


def _ordered_selected_song_ids() -> list[str]:
    selected_song_ids = request.form.getlist("song_ids")
    ordered: list[tuple[int, int, str]] = []
    seen_song_ids: set[str] = set()

    for fallback_index, song_id in enumerate(selected_song_ids):
        if song_id in seen_song_ids:
            continue
        seen_song_ids.add(song_id)

        raw_order = (request.form.get(f"song_order_{song_id}") or "").strip()
        try:
            parsed_order = int(raw_order)
            sort_order = parsed_order if parsed_order > 0 else fallback_index + 1
        except ValueError:
            sort_order = fallback_index + 1

        ordered.append((sort_order, fallback_index, song_id))

    ordered.sort(key=lambda value: (value[0], value[1]))
    return [song_id for _, _, song_id in ordered]


@web_bp.get("/")
def home():
    return redirect(url_for("web.song_list_page"))


@web_bp.get("/auth/setup")
def setup_page():
    if _has_configured_auth_users():
        return redirect(url_for("web.login_page"))
    return render_template("auth/setup.html", error_message=None)


@web_bp.post("/auth/setup")
def setup_submit():
    if _has_configured_auth_users():
        return redirect(url_for("web.login_page"))

    username = request.form.get("username", "").strip()
    email = request.form.get("email", "").strip()
    password = request.form.get("password", "")
    password_confirm = request.form.get("password_confirm", "")

    if not username or not email or not password:
        return render_template(
            "auth/setup.html",
            error_message="Username, email, and password are required.",
        )
    if password != password_confirm:
        return render_template(
            "auth/setup.html",
            error_message="Password confirmation does not match.",
        )
    if User.query.filter(func.lower(User.username) == username.lower()).first():
        return render_template(
            "auth/setup.html",
            error_message="Username already exists.",
        )
    if User.query.filter(func.lower(User.email) == email.lower()).first():
        return render_template(
            "auth/setup.html",
            error_message="Email already exists.",
        )

    user = User(username=username, email=email, role="worship_leader")
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    login_user(user)
    return redirect(url_for("web.song_list_page"))


@web_bp.get("/auth/login")
def login_page():
    if get_current_user() is not None:
        return redirect(url_for("web.song_list_page"))
    if not _has_configured_auth_users():
        return redirect(url_for("web.setup_page"))
    return render_template("auth/login.html", error_message=None, next_url=request.args.get("next"))


@web_bp.post("/auth/login")
def login_submit():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    user = User.query.filter(func.lower(User.username) == username.lower()).first()
    if not user or not user.check_password(password):
        return render_template(
            "auth/login.html",
            error_message="Invalid username or password.",
            next_url=request.form.get("next"),
        )

    login_user(user)
    return redirect(_safe_next_url())


@web_bp.post("/auth/logout")
@login_required
def logout_submit():
    logout_user()
    return redirect(url_for("web.song_list_page"))


@web_bp.get("/auth/change-password")
@login_required
def change_password_page():
    return render_template("auth/change_password.html", error_message=None, success_message=None)


@web_bp.post("/auth/change-password")
@login_required
def change_password_submit():
    user = get_current_user()
    if user is None:
        return redirect(url_for("web.login_page"))

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    new_password_confirm = request.form.get("new_password_confirm", "")

    if not current_password or not new_password or not new_password_confirm:
        return render_template(
            "auth/change_password.html",
            error_message="All password fields are required.",
            success_message=None,
        )
    if not user.check_password(current_password):
        return render_template(
            "auth/change_password.html",
            error_message="Current password is incorrect.",
            success_message=None,
        )
    if new_password != new_password_confirm:
        return render_template(
            "auth/change_password.html",
            error_message="New password confirmation does not match.",
            success_message=None,
        )

    user.set_password(new_password)
    db.session.commit()
    return render_template(
        "auth/change_password.html",
        error_message=None,
        success_message="Password updated successfully.",
    )


@web_bp.get("/songs")
def song_list_page():
    query = Song.query
    filters = {
        "q": request.args.get("q", "").strip(),
        "theme": request.args.get("theme", "").strip(),
        "key": request.args.get("key", "").strip(),
        "tempo": request.args.get("tempo", "").strip(),
    }

    if filters["q"]:
        search_like = f"%{filters['q']}%"
        query = query.filter((Song.title.ilike(search_like)) | (Song.author.ilike(search_like)))
    if filters["theme"]:
        query = query.join(Song.themes).filter(SongTheme.name.ilike(f"%{filters['theme']}%"))
    if filters["key"]:
        query = query.filter(Song.key == filters["key"])
    if filters["tempo"]:
        try:
            query = query.filter(Song.tempo == int(filters["tempo"]))
        except ValueError:
            pass

    songs = query.order_by(Song.title.asc()).all()
    return render_template(
        "songs/list.html",
        songs=songs,
        filters=filters,
        key_options=KEY_OPTIONS,
    )


@web_bp.get("/songs/<int:song_id>")
def song_detail_page(song_id: int):
    song = Song.query.get_or_404(song_id)
    return render_template("songs/detail.html", song=song)


@web_bp.get("/songs/new")
def song_new_page():
    return render_template("songs/form.html", song=None, key_options=KEY_OPTIONS)


@web_bp.post("/songs")
def song_create_page():
    title = request.form.get("title", "").strip()
    key = request.form.get("key", "C").strip() or "C"
    if not title:
        return render_template(
            "songs/form.html",
            song=None,
            key_options=KEY_OPTIONS,
            error_message="Title is required.",
            form_values=request.form,
        )
    if _title_exists(title):
        return render_template(
            "songs/form.html",
            song=None,
            key_options=KEY_OPTIONS,
            error_message=DUPLICATE_TITLE_HINT,
            form_values=request.form,
        )

    lead_sheet = request.form.get("lead_sheet", "")

    song = Song(
        title=title,
        author=request.form.get("author"),
        key=key,
        tempo=request.form.get("tempo", type=int),
        youtube_url=request.form.get("youtube_url"),
        lyrics=lead_sheet,
        chords=lead_sheet,
    )
    db.session.add(song)
    _set_song_themes(song, request.form.get("themes", ""))
    db.session.commit()
    return redirect(url_for("web.song_list_page"))


@web_bp.get("/songs/<int:song_id>/edit")
def song_edit_page(song_id: int):
    song = Song.query.get_or_404(song_id)
    return render_template("songs/form.html", song=song, key_options=KEY_OPTIONS)


@web_bp.post("/songs/<int:song_id>/edit")
def song_update_page(song_id: int):
    song = Song.query.get_or_404(song_id)
    source_key = request.form.get("key", song.key).strip() or song.key
    new_title = request.form.get("title", "").strip()
    if not new_title:
        return render_template(
            "songs/form.html",
            song=song,
            key_options=KEY_OPTIONS,
            error_message="Title is required.",
            form_values=request.form,
        )
    if _title_exists(new_title, exclude_song_id=song.id):
        return render_template(
            "songs/form.html",
            song=song,
            key_options=KEY_OPTIONS,
            error_message=DUPLICATE_TITLE_HINT,
            form_values=request.form,
        )

    preferred_key = request.form.get("preferred_key", source_key)
    action = request.form.get("action", "save")
    lead_sheet = request.form.get("lead_sheet", "")

    if action == "transpose_save":
        lead_sheet = transpose_lead_sheet(lead_sheet, source_key, preferred_key)
        song.key = preferred_key
    else:
        song.key = source_key

    song.title = new_title
    song.author = request.form.get("author")
    song.tempo = request.form.get("tempo", type=int)
    song.youtube_url = request.form.get("youtube_url")
    song.lyrics = lead_sheet
    song.chords = lead_sheet
    _set_song_themes(song, request.form.get("themes", ""))
    db.session.commit()
    return redirect(url_for("web.song_detail_page", song_id=song.id))


@web_bp.post("/songs/<int:song_id>/delete")
@leader_required
def song_delete_page(song_id: int):
    song = Song.query.get_or_404(song_id)
    SetSong.query.filter_by(song_id=song.id).delete()
    song.themes.clear()
    db.session.delete(song)
    db.session.commit()
    return redirect(url_for("web.song_list_page"))


@web_bp.get("/sets")
def set_list_page():
    worship_sets = WorshipSet.query.order_by(WorshipSet.created_at.desc()).all()
    return render_template("sets/list.html", worship_sets=worship_sets)


@web_bp.get("/sets/new")
def set_new_page():
    songs = Song.query.order_by(Song.title.asc()).all()
    return render_template(
        "sets/form.html",
        worship_set=None,
        songs=songs,
        key_options=KEY_OPTIONS,
        selected_song_ids=set(),
        preferred_key_map={},
        order_map={},
    )


@web_bp.post("/sets")
def set_create_page():
    set_name = request.form["name"]
    service_date_raw = request.form.get("service_date")
    service_date = _parse_service_date(service_date_raw)
    selected_song_ids = _ordered_selected_song_ids()

    current_user = get_current_user()
    worship_set = WorshipSet(
        name=set_name,
        service_date=service_date,
        created_by_id=current_user.id if current_user else None,
    )
    db.session.add(worship_set)
    db.session.flush()

    for idx, song_id in enumerate(selected_song_ids):
        preferred_key = request.form.get(f"preferred_key_{song_id}")
        db.session.add(
            SetSong(
                worship_set_id=worship_set.id,
                song_id=int(song_id),
                position=idx,
                preferred_key=preferred_key or None,
            )
        )

    db.session.commit()
    return redirect(url_for("web.set_list_page"))


@web_bp.get("/sets/<int:set_id>/edit")
def set_edit_page(set_id: int):
    worship_set = WorshipSet.query.get_or_404(set_id)
    songs = Song.query.order_by(Song.title.asc()).all()
    selected_song_ids = {item.song_id for item in worship_set.songs}
    preferred_key_map = {
        item.song_id: (item.preferred_key or "")
        for item in worship_set.songs
    }
    order_map = {item.song_id: item.position + 1 for item in worship_set.songs}
    return render_template(
        "sets/form.html",
        worship_set=worship_set,
        songs=songs,
        key_options=KEY_OPTIONS,
        selected_song_ids=selected_song_ids,
        preferred_key_map=preferred_key_map,
        order_map=order_map,
    )


@web_bp.post("/sets/<int:set_id>/edit")
def set_update_page(set_id: int):
    worship_set = WorshipSet.query.get_or_404(set_id)
    worship_set.name = request.form["name"]
    worship_set.service_date = _parse_service_date(request.form.get("service_date"))

    SetSong.query.filter_by(worship_set_id=worship_set.id).delete()
    selected_song_ids = _ordered_selected_song_ids()
    for idx, song_id in enumerate(selected_song_ids):
        preferred_key = request.form.get(f"preferred_key_{song_id}")
        db.session.add(
            SetSong(
                worship_set_id=worship_set.id,
                song_id=int(song_id),
                position=idx,
                preferred_key=preferred_key or None,
            )
        )

    db.session.commit()
    return redirect(url_for("web.set_list_page"))


@web_bp.post("/sets/<int:set_id>/delete")
def set_delete_page(set_id: int):
    worship_set = WorshipSet.query.get_or_404(set_id)
    db.session.delete(worship_set)
    db.session.commit()
    return redirect(url_for("web.set_list_page"))


@web_bp.get("/sets/<int:set_id>/preview")
def set_preview_page(set_id: int):
    worship_set = WorshipSet.query.get_or_404(set_id)
    return render_template("sets/preview.html", worship_set=worship_set)


@web_bp.get("/sets/<int:set_id>/preview/phone")
def set_preview_phone_page(set_id: int):
    worship_set = WorshipSet.query.get_or_404(set_id)
    payload = worship_set.to_dict()
    phone_pages = set_to_phone_preview_pages(payload)
    return render_template(
        "sets/preview_phone.html",
        worship_set=worship_set,
        phone_pages=phone_pages,
        key_options=KEY_OPTIONS,
        hide_chrome=True,
    )


@web_bp.get("/sets/<int:set_id>/preview/pdf")
def set_preview_pdf(set_id: int):
    worship_set = WorshipSet.query.get_or_404(set_id)
    payload = worship_set.to_dict()
    pdf_bytes = set_to_pdf_bytes(payload)
    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=False,
        download_name=f"{worship_set.name}.pdf",
    )


@web_bp.get("/contact")
def contact_page():
    return render_template("contact.html")
