import re

NOTES_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
NOTES_FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
NOTE_INDEX = {note: i for i, note in enumerate(NOTES_SHARP)}
NOTE_INDEX.update({note: i for i, note in enumerate(NOTES_FLAT)})

CHORD_TOKEN_PATTERN = re.compile(
    r"^(?P<root>[A-G](?:#|b)?)"
    r"(?P<quality>(?:(?:maj|min|dim|aug|sus|add|m|M|\d|[#b]|\(|\)|\+|-)+)?)"
    r"(?:/(?P<bass>[A-G](?:#|b)?))?$"
)
TOKEN_SPLIT_PATTERN = re.compile(r"(\s+)")
LEADING_PUNCT = "([{\"'"
TRAILING_PUNCT = ".,;:!?)]}\"'"


def normalize_note(note: str) -> str:
    if note not in NOTE_INDEX:
        raise ValueError(f"Unsupported note: {note}")
    return note


def transpose_note(note: str, semitones: int, prefer_flats: bool = False) -> str:
    normalized = normalize_note(note)
    notes = NOTES_FLAT if prefer_flats else NOTES_SHARP
    idx = NOTE_INDEX[normalized]
    new_idx = (idx + semitones) % 12
    return notes[new_idx]


def semitone_distance(from_key: str, to_key: str) -> int:
    return NOTE_INDEX[normalize_note(to_key)] - NOTE_INDEX[normalize_note(from_key)]


def _split_wrapping_punctuation(token: str) -> tuple[str, str, str]:
    start = 0
    end = len(token)
    while start < end and token[start] in LEADING_PUNCT:
        start += 1
    while end > start and token[end - 1] in TRAILING_PUNCT:
        end -= 1
    return token[:start], token[start:end], token[end:]


def is_chord_token(token: str) -> bool:
    stripped = token.strip()
    if not stripped:
        return False
    return CHORD_TOKEN_PATTERN.fullmatch(stripped) is not None


def transpose_chord_symbol(chord: str, semitones: int, prefer_flats: bool = False) -> str:
    leading, core, trailing = _split_wrapping_punctuation(chord)
    match = CHORD_TOKEN_PATTERN.fullmatch(core.strip())
    if not match:
        return chord

    root = match.group("root")
    quality = match.group("quality") or ""
    bass = match.group("bass")
    new_root = transpose_note(root, semitones, prefer_flats=prefer_flats)
    if bass:
        new_bass = transpose_note(bass, semitones, prefer_flats=prefer_flats)
        return f"{leading}{new_root}{quality}/{new_bass}{trailing}"
    return f"{leading}{new_root}{quality}{trailing}"


def _is_chord_dominant_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False

    tokens = [part for part in TOKEN_SPLIT_PATTERN.split(stripped) if part and not part.isspace()]
    if not tokens:
        return False

    chord_count = 0
    for token in tokens:
        _, core, _ = _split_wrapping_punctuation(token)
        if is_chord_token(core):
            chord_count += 1

    if chord_count == 0:
        return False
    if len(tokens) <= 2:
        return True
    if chord_count >= 2 and (chord_count / len(tokens)) >= 0.5:
        return True
    return chord_count >= 1 and "  " in line and (chord_count / len(tokens)) >= 0.34


def is_chord_dominant_line(line: str) -> bool:
    return _is_chord_dominant_line(line)


def transpose_chord_line(line: str, semitones: int, prefer_flats: bool = False) -> str:
    if not _is_chord_dominant_line(line):
        return line

    parts = TOKEN_SPLIT_PATTERN.split(line)
    output = []
    for part in parts:
        if not part or part.isspace():
            output.append(part)
            continue
        output.append(transpose_chord_symbol(part, semitones, prefer_flats=prefer_flats))
    return "".join(output)


def transpose_song_chords(chords_text: str, from_key: str, to_key: str) -> str:
    if not chords_text:
        return chords_text
    semitones = semitone_distance(from_key, to_key)
    prefer_flats = "b" in to_key
    return "\n".join(
        transpose_chord_line(line, semitones, prefer_flats=prefer_flats)
        for line in chords_text.splitlines()
    )


def transpose_lead_sheet(text: str, from_key: str, to_key: str) -> str:
    return transpose_song_chords(text, from_key, to_key)
