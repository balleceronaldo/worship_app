from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=True)
    role = db.Column(db.String(30), nullable=False, default="musician")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        if not self.password_hash:
            return False
        return check_password_hash(self.password_hash, password)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "username": self.username,
            "email": self.email,
            "role": self.role,
            "created_at": self.created_at.isoformat(),
        }


class SongTheme(db.Model):
    __tablename__ = "song_themes"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)

    songs = db.relationship(
        "Song",
        secondary="song_theme_map",
        back_populates="themes",
    )


song_theme_map = db.Table(
    "song_theme_map",
    db.Column("song_id", db.Integer, db.ForeignKey("songs.id"), primary_key=True),
    db.Column("theme_id", db.Integer, db.ForeignKey("song_themes.id"), primary_key=True),
)


class Song(db.Model):
    __tablename__ = "songs"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), unique=True, nullable=False)
    author = db.Column(db.String(120), nullable=True)
    key = db.Column(db.String(10), nullable=False)
    tempo = db.Column(db.Integer, nullable=True)
    youtube_url = db.Column(db.String(255), nullable=True)
    lyrics = db.Column(db.Text, nullable=False)
    chords = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    themes = db.relationship(
        "SongTheme",
        secondary=song_theme_map,
        back_populates="songs",
    )
    chord_sections = db.relationship(
        "SongChord",
        back_populates="song",
        cascade="all, delete-orphan",
    )

    @property
    def lead_sheet_text(self) -> str:
        lyrics_text = (self.lyrics or "").strip("\n")
        chords_text = (self.chords or "").strip("\n")

        if lyrics_text and chords_text and lyrics_text != chords_text:
            return f"{chords_text}\n\n{lyrics_text}"
        return lyrics_text or chords_text

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "author": self.author,
            "key": self.key,
            "tempo": self.tempo,
            "youtube_url": self.youtube_url,
            "lyrics": self.lyrics,
            "chords": self.chords,
            "lead_sheet": self.lead_sheet_text,
            "themes": [theme.name for theme in self.themes],
            "chord_sections": [section.to_dict() for section in self.chord_sections],
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class SongChord(db.Model):
    __tablename__ = "song_chords"

    id = db.Column(db.Integer, primary_key=True)
    song_id = db.Column(db.Integer, db.ForeignKey("songs.id"), nullable=False)
    section_name = db.Column(db.String(50), nullable=False, default="main")
    chord_line = db.Column(db.Text, nullable=False)

    song = db.relationship("Song", back_populates="chord_sections")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "song_id": self.song_id,
            "section_name": self.section_name,
            "chord_line": self.chord_line,
        }


class WorshipSet(db.Model):
    __tablename__ = "worship_sets"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    service_date = db.Column(db.Date, nullable=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    created_by = db.relationship("User")
    songs = db.relationship(
        "SetSong",
        back_populates="worship_set",
        cascade="all, delete-orphan",
        order_by="SetSong.position",
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "service_date": self.service_date.isoformat() if self.service_date else None,
            "created_by_id": self.created_by_id,
            "songs": [set_song.to_dict() for set_song in self.songs],
            "created_at": self.created_at.isoformat(),
        }


class SetSong(db.Model):
    __tablename__ = "set_songs"

    id = db.Column(db.Integer, primary_key=True)
    worship_set_id = db.Column(db.Integer, db.ForeignKey("worship_sets.id"), nullable=False)
    song_id = db.Column(db.Integer, db.ForeignKey("songs.id"), nullable=False)
    position = db.Column(db.Integer, nullable=False, default=0)
    preferred_key = db.Column(db.String(10), nullable=True)

    worship_set = db.relationship("WorshipSet", back_populates="songs")
    song = db.relationship("Song")

    __table_args__ = (
        db.UniqueConstraint("worship_set_id", "position", name="uq_set_song_position"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "worship_set_id": self.worship_set_id,
            "song_id": self.song_id,
            "position": self.position,
            "preferred_key": self.preferred_key,
            "song": self.song.to_dict() if self.song else None,
        }
