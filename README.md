# Worship App (Flask)

Initial scaffold for a worship planning app with songs, chord transposition, set planning, and export support.

## Stack
- Backend: Flask + SQLAlchemy
- DB: SQLite by default (`sqlite:///worship_app.db`), PostgreSQL-ready via `DATABASE_URL`
- Frontend: Jinja templates + HTML/CSS
- Music logic: Python transposition utilities

## Run
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
set FLASK_APP=run.py
flask db upgrade
python run.py
```

Open:
- `http://127.0.0.1:5000/auth/login`
- `http://127.0.0.1:5000/songs`
- `http://127.0.0.1:5000/sets`

## Project Structure
```text
worship_app/
  app/
    auth.py
    __init__.py
    config.py
    extensions.py
    models.py
    routes/
      api.py
      web.py
    utils/
      chords.py
      exporters.py
    templates/
      base.html
      songs/
      sets/
    static/
      styles.css
  run.py
  migrations/
  tests/
  requirements.txt
```

## Database Schema (Core Tables)
- `users`: `id`, `username`, `email`, `role`, `created_at`
- `songs`: `id`, `title`, `author`, `key`, `tempo`, `lyrics`, `chords`, timestamps
- `songs` note: `lyrics/chords` are used as a unified lead-sheet text block in this scaffold (`lead_sheet` in API responses).
- `song_chords`: `id`, `song_id`, `section_name`, `chord_line`
- `song_themes`: `id`, `name`
- `song_theme_map`: many-to-many between songs and themes
- `worship_sets`: `id`, `name`, `service_date`, `created_by_id`, `created_at`
- `set_songs`: `id`, `worship_set_id`, `song_id`, `position`, `preferred_key`

## Authentication & Roles
- Web app now uses real login sessions.
- First run setup: open `/auth/setup` if no users exist, then create the first `worship_leader`.
- Logged-out users can use all app features except deleting songs.
- Deleting songs requires an authenticated `worship_leader`.
- Logged-in users can change password from `/auth/change-password` or `POST /api/auth/change-password`.

## REST API Endpoints

### Songs
- `GET /api/songs` (supports `?q=`, `?theme=`, `?tempo=`, `?key=`)
- `GET /api/songs/export?format=json|csv` (database export of songs)
- `POST /api/songs/import` (multipart file upload from exported JSON/CSV; supports `on_duplicate=replace|error|skip|rename`, default `replace`; supports dry run with `validate_only=true`)
- `GET /api/songs/<id>`
- `POST /api/songs` (accepts `lead_sheet`)
- `PUT /api/songs/<id>` (accepts `lead_sheet`)
- `DELETE /api/songs/<id>` (leader)
- `POST /api/songs/<id>/transpose` (body: `{ "to_key": "D", "lead_sheet": "..." }`)
- `GET /api/songs/<id>/chords`
- `POST /api/songs/<id>/chords`

### Sets
- `GET /api/sets`
- `GET /api/sets/<id>`
- `POST /api/sets`
- `PUT /api/sets/<id>`
- `DELETE /api/sets/<id>`
- `POST /api/sets/<id>/reorder`
- `GET /api/sets/<id>/export?format=text|pdf|pdf_phone|docx` (filename uses set name, but set name is not printed inside exported content)

### Auth
- `POST /api/auth/login`
- `POST /api/auth/change-password` (requires logged-in session)
- `POST /api/auth/logout`

## Song Name Rules
- Duplicate song titles are blocked on create/edit.
- If you need another arrangement/version of the same song, add extra text in the title, for example `Way Maker (Acoustic)` or `How Great Is Our God - Youth Version`.
- Import behavior is upsert by default (`replace`): matching titles update existing songs, new titles are appended.

### Users
- `POST /api/users` (requires `username`, `email`, `password`, `role`)

## Migrations
Use Flask-Migrate for all schema changes:
```bash
set FLASK_APP=run.py
flask db migrate -m your_change_name
flask db upgrade
```

Migration files are stored in `migrations/`.

## PDF Preview
- Open set preview page from the sets list.
- Route: `/sets/<set_id>/preview` with inline PDF render before downloading.
- Phone PDF export uses page size `76.47mm x 162.15mm`, keeps a small top margin for readability, and auto-adjusts per-song font size so lines fit the page width.

## Chord Transposition Example
Implemented in `app/utils/chords.py`.

```python
from app.utils.chords import transpose_song_chords

lead_sheet = "[Intro] D  F#m  Bm  Em7  A\nD       F#m      Bm7\nI can hear the sound"
result = transpose_song_chords(lead_sheet, from_key="D", to_key="E")
print(result)
```

This handles:
- Major/minor roots
- Extensions (`7`, `maj7`, `sus4`, etc.)
- Slash chords (`G/B`, `D/F#`)
- Mixed lead-sheet format (chord lines + lyric lines together)
- Chord-dominant line detection so lyric lines are preserved

## Tests
Run:
```bash
pytest -q
```

Included:
- `tests/test_chords.py` for transposition behavior.
- `tests/test_pdf_export.py` for PDF pagination boundaries and chord/lyric page-break safety.
