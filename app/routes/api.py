import csv
import json
import re
from datetime import datetime
from io import BytesIO
from io import StringIO

from flask import Blueprint, jsonify, request, send_file
from sqlalchemy import func

from ..auth import get_current_user, login_user, logout_user
from ..extensions import db
from ..models import SetSong, Song, SongChord, SongTheme, User, WorshipSet
from ..utils.chords import is_chord_dominant_line, transpose_song_chords
from ..utils.exporters import (
    set_to_docx_bytes,
    set_to_pdf_bytes,
    set_to_phone_pdf_bytes,
)

api_bp = Blueprint("api", __name__)
DUPLICATE_TITLE_HINT = (
    "Song title already exists. If this is another version, add more text in "
    "the title (example: 'How Great Is Our God (Acoustic)')."
)


def _require_leader() -> tuple[bool, tuple]:
    session_user = get_current_user()
    if session_user and session_user.role == "worship_leader":
        return True, ()
    return False, (jsonify({"error": "Requires authenticated worship_leader"}), 403)


def _require_authenticated_user() -> tuple[bool, tuple]:
    session_user = get_current_user()
    if session_user:
        return True, ()
    return False, (jsonify({"error": "Authentication required"}), 401)


def _upsert_themes(song: Song, theme_names: list[str]) -> None:
    if theme_names is None:
        return
    song.themes.clear()
    for name in theme_names:
        clean = name.strip()
        if not clean:
            continue
        theme = SongTheme.query.filter_by(name=clean).first()
        if not theme:
            theme = SongTheme(name=clean)
            db.session.add(theme)
        song.themes.append(theme)


def _payload_to_lead_sheet(payload: dict) -> str:
    if "lead_sheet" in payload:
        return payload.get("lead_sheet", "")

    lyrics = payload.get("lyrics", "")
    chords = payload.get("chords", "")
    if lyrics and chords:
        if lyrics.strip() == chords.strip():
            return lyrics
        return f"{chords}\n\n{lyrics}"
    return lyrics or chords or ""


def _safe_filename(raw: str, fallback: str) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|]", "_", raw or "")
    cleaned = cleaned.strip().strip(".")
    return cleaned or fallback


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


def _find_song_by_title(title: str) -> Song | None:
    normalized = _normalize_title(title)
    if not normalized:
        return None
    return (
        Song.query.filter(func.lower(func.trim(Song.title)) == normalized)
        .order_by(Song.id.asc())
        .first()
    )


def _parse_tempo(value) -> int | None:
    if value in (None, ""):
        return None
    return int(value)


def _parse_bool(value) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _parse_themes(value) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return []


def _versioned_title(base_title: str, taken_titles: set[str]) -> str:
    n = 2
    while True:
        candidate = f"{base_title} (Version {n})"
        if _normalize_title(candidate) not in taken_titles:
            return candidate
        n += 1


def _detect_import_format(filename: str, format_name: str) -> str:
    if format_name in {"json", "csv"}:
        return format_name
    if filename.lower().endswith(".csv"):
        return "csv"
    if filename.lower().endswith(".json"):
        return "json"
    raise ValueError("Unsupported import file format. Use .json or .csv")


def _parse_import_records(file_text: str, import_format: str) -> list[dict]:
    if import_format == "csv":
        reader = csv.DictReader(StringIO(file_text))
        return [dict(row) for row in reader]

    try:
        payload = json.loads(file_text)
    except json.JSONDecodeError as exc:
        raise ValueError("Invalid JSON file") from exc

    if isinstance(payload, dict) and isinstance(payload.get("songs"), list):
        return payload["songs"]
    if isinstance(payload, list):
        return payload
    raise ValueError("JSON must be either an array of songs or an object with 'songs'")


def _song_export_record(song: Song) -> dict:
    return {
        "id": song.id,
        "title": song.title,
        "author": song.author,
        "key": song.key,
        "tempo": song.tempo,
        "youtube_url": song.youtube_url,
        "themes": [theme.name for theme in song.themes],
        "lead_sheet": song.lead_sheet_text,
        "created_at": song.created_at.isoformat(),
        "updated_at": song.updated_at.isoformat(),
    }


def _lead_sheet_line_items(lead_sheet: str) -> list[dict]:
    lines = [
        {
            "text": line,
            "is_chord_line": is_chord_dominant_line(line),
        }
        for line in lead_sheet.splitlines()
    ]
    if not lines:
        lines.append({"text": "", "is_chord_line": False})
    return lines


@api_bp.get("/songs")
def list_songs():
    query = Song.query
    key = request.args.get("key")
    tempo = request.args.get("tempo", type=int)
    theme = request.args.get("theme")
    search = request.args.get("q")

    if key:
        query = query.filter(Song.key == key)
    if tempo:
        query = query.filter(Song.tempo == tempo)
    if theme:
        query = query.join(Song.themes).filter(SongTheme.name.ilike(f"%{theme}%"))
    if search:
        search_like = f"%{search}%"
        query = query.filter((Song.title.ilike(search_like)) | (Song.author.ilike(search_like)))

    songs = query.order_by(Song.title.asc()).all()
    return jsonify([song.to_dict() for song in songs])


@api_bp.post("/songs/import")
def import_songs_database():
    upload = request.files.get("file")
    if not upload or not upload.filename:
        return jsonify({"error": "File is required"}), 400

    on_duplicate = (
        request.form.get("on_duplicate")
        or request.args.get("on_duplicate")
        or "replace"
    ).lower()
    validate_only = _parse_bool(
        request.form.get("validate_only") or request.args.get("validate_only")
    )
    if on_duplicate not in {"replace", "error", "skip", "rename"}:
        return (
            jsonify({"error": "on_duplicate must be one of: replace, error, skip, rename"}),
            400,
        )

    try:
        raw_text = upload.stream.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        return jsonify({"error": "Only UTF-8 files are supported"}), 400

    format_name = request.form.get("format", request.args.get("format", "")).lower()
    try:
        import_format = _detect_import_format(upload.filename, format_name)
        records = _parse_import_records(raw_text, import_format)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    taken_titles = {
        _normalize_title(title)
        for (title,) in db.session.query(Song.title).all()
        if title and _normalize_title(title)
    }
    created = 0
    replaced = 0
    unchanged = 0
    skipped = 0
    renamed = []
    errors = []

    for idx, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            errors.append(f"Row {idx}: invalid record")
            continue

        title = str(record.get("title", "")).strip()
        if not title:
            errors.append(f"Row {idx}: title is required")
            continue

        normalized = _normalize_title(title)
        if normalized in taken_titles:
            existing_song = _find_song_by_title(title)
            if on_duplicate == "replace":
                if not existing_song:
                    errors.append(f"Row {idx}: duplicate title '{title}' could not be matched")
                    continue

                key = str(record.get("key", existing_song.key or "C")).strip() or "C"
                try:
                    tempo = _parse_tempo(record.get("tempo", existing_song.tempo))
                except ValueError:
                    errors.append(f"Row {idx}: tempo must be numeric")
                    continue

                author = record.get("author") if "author" in record else existing_song.author
                youtube_url = record.get("youtube_url") if "youtube_url" in record else existing_song.youtube_url
                lead_sheet = (
                    _payload_to_lead_sheet(record)
                    if any(field in record for field in ("lead_sheet", "lyrics", "chords"))
                    else existing_song.lead_sheet_text
                )
                themes = (
                    _parse_themes(record.get("themes"))
                    if "themes" in record
                    else [theme.name for theme in existing_song.themes]
                )

                existing_themes = sorted(theme.name for theme in existing_song.themes)
                changed = any(
                    [
                        existing_song.author != author,
                        existing_song.key != key,
                        existing_song.tempo != tempo,
                        existing_song.youtube_url != youtube_url,
                        existing_song.lead_sheet_text != lead_sheet,
                        existing_themes != sorted(themes),
                    ]
                )

                existing_song.author = author
                existing_song.key = key
                existing_song.tempo = tempo
                existing_song.youtube_url = youtube_url
                existing_song.lyrics = lead_sheet
                existing_song.chords = lead_sheet
                _upsert_themes(existing_song, themes)

                if changed:
                    replaced += 1
                else:
                    unchanged += 1
                continue

            if on_duplicate == "skip":
                skipped += 1
                continue
            if on_duplicate == "rename":
                renamed_title = _versioned_title(title, taken_titles)
                renamed.append({"from": title, "to": renamed_title, "row": idx})
                title = renamed_title
                normalized = _normalize_title(title)
            else:
                errors.append(f"Row {idx}: duplicate title '{title}'")
                continue

        key = str(record.get("key", "C")).strip() or "C"
        try:
            tempo = _parse_tempo(record.get("tempo"))
        except ValueError:
            errors.append(f"Row {idx}: tempo must be numeric")
            continue

        lead_sheet = _payload_to_lead_sheet(record)
        song = Song(
            title=title,
            author=(record.get("author") or None),
            key=key,
            tempo=tempo,
            youtube_url=record.get("youtube_url"),
            lyrics=lead_sheet,
            chords=lead_sheet,
        )
        _upsert_themes(song, _parse_themes(record.get("themes")))
        db.session.add(song)
        taken_titles.add(normalized)
        created += 1

    if errors:
        db.session.rollback()
        return (
            jsonify(
                {
                    "error": "Import failed",
                    "details": errors,
                    "hint": DUPLICATE_TITLE_HINT,
                    "validate_only": validate_only,
                }
            ),
            409,
        )

    if validate_only:
        db.session.rollback()
        return (
            jsonify(
                {
                    "message": "Validation successful. No changes applied.",
                    "validate_only": True,
                    "created": created,
                    "replaced": replaced,
                    "unchanged": unchanged,
                    "skipped": skipped,
                    "renamed": renamed,
                }
            ),
            200,
        )

    db.session.commit()
    return (
        jsonify(
            {
                "message": "Songs imported successfully",
                "validate_only": False,
                "created": created,
                "replaced": replaced,
                "unchanged": unchanged,
                "skipped": skipped,
                "renamed": renamed,
            }
        ),
        201,
    )


@api_bp.get("/songs/export")
def export_songs_database():
    songs = Song.query.order_by(Song.title.asc()).all()
    format_name = request.args.get("format", "json").lower()
    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    filename = f"songs_database_export_{timestamp}"

    if format_name == "csv":
        output = StringIO()
        writer = csv.DictWriter(
            output,
            fieldnames=[
                "id",
                "title",
                "author",
                "key",
                "tempo",
                "youtube_url",
                "themes",
                "lead_sheet",
                "created_at",
                "updated_at",
            ],
        )
        writer.writeheader()
        for song in songs:
            row = _song_export_record(song)
            row["themes"] = ", ".join(row["themes"])
            writer.writerow(row)

        return send_file(
            BytesIO(output.getvalue().encode("utf-8")),
            mimetype="text/csv",
            as_attachment=True,
            download_name=f"{filename}.csv",
        )

    payload = {
        "exported_at": datetime.utcnow().isoformat() + "Z",
        "count": len(songs),
        "songs": [_song_export_record(song) for song in songs],
    }
    return send_file(
        BytesIO(json.dumps(payload, indent=2).encode("utf-8")),
        mimetype="application/json",
        as_attachment=True,
        download_name=f"{filename}.json",
    )


@api_bp.get("/songs/<int:song_id>")
def get_song(song_id: int):
    song = Song.query.get_or_404(song_id)
    return jsonify(song.to_dict())


@api_bp.post("/songs")
def create_song():
    payload = request.get_json() or {}
    title = str(payload.get("title", "")).strip()
    if not title:
        return jsonify({"error": "title is required"}), 400
    if _title_exists(title):
        return jsonify({"error": DUPLICATE_TITLE_HINT}), 409

    key = str(payload.get("key", "")).strip()
    if not key:
        return jsonify({"error": "key is required"}), 400

    lead_sheet = _payload_to_lead_sheet(payload)
    song = Song(
        title=title,
        author=payload.get("author"),
        key=key,
        tempo=payload.get("tempo"),
        youtube_url=payload.get("youtube_url"),
        lyrics=lead_sheet,
        chords=lead_sheet,
    )
    _upsert_themes(song, payload.get("themes", []))
    db.session.add(song)
    db.session.commit()
    return jsonify(song.to_dict()), 201


@api_bp.put("/songs/<int:song_id>")
def update_song(song_id: int):
    song = Song.query.get_or_404(song_id)
    payload = request.get_json() or {}

    if "title" in payload:
        new_title = str(payload.get("title") or "").strip()
        if not new_title:
            return jsonify({"error": "title cannot be empty"}), 400
        if _title_exists(new_title, exclude_song_id=song.id):
            return jsonify({"error": DUPLICATE_TITLE_HINT}), 409
        song.title = new_title

    for field in ("author", "key", "tempo", "youtube_url"):
        if field in payload:
            setattr(song, field, payload[field])

    if any(field in payload for field in ("lead_sheet", "lyrics", "chords")):
        lead_sheet = _payload_to_lead_sheet(payload)
        song.lyrics = lead_sheet
        song.chords = lead_sheet

    _upsert_themes(song, payload.get("themes"))
    db.session.commit()
    return jsonify(song.to_dict())


@api_bp.delete("/songs/<int:song_id>")
def delete_song(song_id: int):
    ok, err = _require_leader()
    if not ok:
        return err
    song = Song.query.get_or_404(song_id)
    db.session.delete(song)
    db.session.commit()
    return "", 204


@api_bp.post("/songs/<int:song_id>/transpose")
def transpose_song(song_id: int):
    song = Song.query.get_or_404(song_id)
    payload = request.get_json() or {}
    to_key = payload.get("to_key")
    from_key = payload.get("from_key", song.key)
    if not to_key:
        return jsonify({"error": "Missing to_key"}), 400
    source_text = payload.get("lead_sheet", song.lead_sheet_text)
    transposed = transpose_song_chords(source_text, from_key, to_key)
    return jsonify(
        {
            "song_id": song.id,
            "from_key": from_key,
            "to_key": to_key,
            "transposed_lead_sheet": transposed,
            "transposed_chords": transposed,
            "line_items": _lead_sheet_line_items(transposed),
        }
    )


@api_bp.get("/songs/<int:song_id>/chords")
def list_song_chords(song_id: int):
    song = Song.query.get_or_404(song_id)
    return jsonify([section.to_dict() for section in song.chord_sections])


@api_bp.post("/songs/<int:song_id>/chords")
def create_song_chord(song_id: int):
    Song.query.get_or_404(song_id)
    payload = request.get_json() or {}
    section = SongChord(
        song_id=song_id,
        section_name=payload.get("section_name", "main"),
        chord_line=payload["chord_line"],
    )
    db.session.add(section)
    db.session.commit()
    return jsonify(section.to_dict()), 201


@api_bp.get("/sets")
def list_sets():
    sets = WorshipSet.query.order_by(WorshipSet.created_at.desc()).all()
    return jsonify([w.to_dict() for w in sets])


@api_bp.get("/sets/<int:set_id>")
def get_set(set_id: int):
    worship_set = WorshipSet.query.get_or_404(set_id)
    return jsonify(worship_set.to_dict())


@api_bp.post("/sets")
def create_set():
    payload = request.get_json() or {}
    date_raw = payload.get("service_date")
    date_parsed = datetime.strptime(date_raw, "%Y-%m-%d").date() if date_raw else None
    session_user = get_current_user()

    worship_set = WorshipSet(
        name=payload["name"],
        service_date=date_parsed,
        created_by_id=payload.get("created_by_id") or (session_user.id if session_user else None),
    )
    db.session.add(worship_set)
    db.session.flush()

    for idx, item in enumerate(payload.get("songs", [])):
        set_song = SetSong(
            worship_set_id=worship_set.id,
            song_id=item["song_id"],
            position=item.get("position", idx),
            preferred_key=item.get("preferred_key"),
        )
        db.session.add(set_song)

    db.session.commit()
    return jsonify(worship_set.to_dict()), 201


@api_bp.put("/sets/<int:set_id>")
def update_set(set_id: int):
    worship_set = WorshipSet.query.get_or_404(set_id)
    payload = request.get_json() or {}

    if "name" in payload:
        worship_set.name = payload["name"]
    if "service_date" in payload:
        service_date = payload["service_date"]
        worship_set.service_date = (
            datetime.strptime(service_date, "%Y-%m-%d").date() if service_date else None
        )

    if "songs" in payload:
        existing = {s.id: s for s in worship_set.songs}
        keep_ids = set()
        for idx, item in enumerate(payload["songs"]):
            set_song_id = item.get("id")
            if set_song_id and set_song_id in existing:
                set_song = existing[set_song_id]
                set_song.position = item.get("position", idx)
                set_song.preferred_key = item.get("preferred_key")
                set_song.song_id = item.get("song_id", set_song.song_id)
                keep_ids.add(set_song_id)
            else:
                db.session.add(
                    SetSong(
                        worship_set_id=worship_set.id,
                        song_id=item["song_id"],
                        position=item.get("position", idx),
                        preferred_key=item.get("preferred_key"),
                    )
                )
        for existing_item in worship_set.songs:
            if existing_item.id not in keep_ids and existing_item.id in existing:
                db.session.delete(existing_item)

    db.session.commit()
    return jsonify(worship_set.to_dict())


@api_bp.post("/sets/<int:set_id>/reorder")
def reorder_set(set_id: int):
    worship_set = WorshipSet.query.get_or_404(set_id)
    payload = request.get_json() or {}
    ordered_ids = payload.get("ordered_set_song_ids", [])
    if not ordered_ids:
        return jsonify({"error": "ordered_set_song_ids required"}), 400

    set_songs = {item.id: item for item in worship_set.songs}
    for position, set_song_id in enumerate(ordered_ids):
        if set_song_id in set_songs:
            set_songs[set_song_id].position = position

    db.session.commit()
    return jsonify(worship_set.to_dict())


@api_bp.delete("/sets/<int:set_id>")
def delete_set(set_id: int):
    worship_set = WorshipSet.query.get_or_404(set_id)
    db.session.delete(worship_set)
    db.session.commit()
    return "", 204


@api_bp.get("/sets/<int:set_id>/export")
def export_set(set_id: int):
    worship_set = WorshipSet.query.get_or_404(set_id)
    format_name = request.args.get("format", "").lower()
    payload = worship_set.to_dict()
    safe_set_name = _safe_filename(worship_set.name, "worship_set")

    if format_name not in {"pdf", "pdf_phone", "docx"}:
        return jsonify({"error": "format must be one of: pdf, pdf_phone, docx"}), 400

    if format_name == "pdf":
        pdf_bytes = set_to_pdf_bytes(payload)
        return send_file(
            BytesIO(pdf_bytes),
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"{safe_set_name}.pdf",
        )

    if format_name == "pdf_phone":
        pdf_bytes = set_to_phone_pdf_bytes(payload)
        return send_file(
            BytesIO(pdf_bytes),
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"{safe_set_name}_phone.pdf",
        )

    if format_name == "docx":
        docx_bytes = set_to_docx_bytes(payload)
        return send_file(
            BytesIO(docx_bytes),
            mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            as_attachment=True,
            download_name=f"{safe_set_name}.docx",
        )


@api_bp.post("/users")
def create_user():
    has_password_user = User.query.filter(User.password_hash.isnot(None)).first() is not None
    if has_password_user:
        ok, err = _require_leader()
        if not ok:
            return err

    payload = request.get_json() or {}
    username = str(payload.get("username", "")).strip()
    email = str(payload.get("email", "")).strip()
    password = payload.get("password")
    role = payload.get("role", "musician")

    if not username or not email:
        return jsonify({"error": "username and email are required"}), 400
    if not password:
        return jsonify({"error": "password is required"}), 400
    if role not in {"worship_leader", "musician"}:
        return jsonify({"error": "role must be worship_leader or musician"}), 400
    if User.query.filter(func.lower(User.username) == username.lower()).first():
        return jsonify({"error": "username already exists"}), 409
    if User.query.filter(func.lower(User.email) == email.lower()).first():
        return jsonify({"error": "email already exists"}), 409

    user = User(
        username=username,
        email=email,
        role=role,
    )
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return jsonify(user.to_dict()), 201


@api_bp.post("/auth/login")
def api_login():
    payload = request.get_json() or {}
    username = str(payload.get("username", "")).strip()
    password = payload.get("password", "")
    if not username or not password:
        return jsonify({"error": "username and password are required"}), 400

    user = User.query.filter(func.lower(User.username) == username.lower()).first()
    if not user or not user.check_password(password):
        return jsonify({"error": "Invalid credentials"}), 401

    login_user(user)
    return jsonify({"message": "Logged in", "user": user.to_dict()})


@api_bp.post("/auth/change-password")
def api_change_password():
    ok, err = _require_authenticated_user()
    if not ok:
        return err

    payload = request.get_json() or {}
    current_password = payload.get("current_password", "")
    new_password = payload.get("new_password", "")
    new_password_confirm = payload.get("new_password_confirm", "")
    session_user = get_current_user()

    if session_user is None:
        return jsonify({"error": "Authentication required"}), 401
    if not current_password or not new_password or not new_password_confirm:
        return jsonify({"error": "current_password, new_password, and new_password_confirm are required"}), 400
    if not session_user.check_password(current_password):
        return jsonify({"error": "Current password is incorrect"}), 401
    if new_password != new_password_confirm:
        return jsonify({"error": "new_password and new_password_confirm do not match"}), 400

    session_user.set_password(new_password)
    db.session.commit()
    return jsonify({"message": "Password updated successfully"})


@api_bp.post("/auth/logout")
def api_logout():
    logout_user()
    return jsonify({"message": "Logged out"})
