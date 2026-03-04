from io import BytesIO

from pypdf import PdfReader

from app.utils.chords import is_chord_dominant_line
from app.utils.exporters import (
    set_to_pdf_bytes,
    set_to_phone_pdf_bytes,
    set_to_phone_preview_pages,
)


def _find_page_index(pages: list[str], needle: str) -> int:
    for idx, text in enumerate(pages):
        if needle in text:
            return idx
    raise AssertionError(f"Text not found in PDF pages: {needle}")


def _build_lead_sheet_pairs(pair_count: int) -> str:
    lines: list[str] = []
    for idx in range(pair_count):
        lines.append("D      A/C#   Bm7    G")
        lines.append(f"lyric line {idx}")
    return "\n".join(lines)


def _content_lines_without_footer(page_text: str) -> list[str]:
    lines = [line.strip() for line in page_text.splitlines() if line.strip()]
    if lines and lines[-1].startswith("Copyright (c)"):
        lines = lines[:-1]
    return lines


def test_pdf_starts_next_song_on_new_page_after_previous_song_finishes():
    first_song = _build_lead_sheet_pairs(45)  # multi-page content
    second_song = "G      D/F#   Em7    C\nsecond song lyric line"

    payload = {
        "name": "Set",
        "songs": [
            {
                "position": 0,
                "preferred_key": None,
                "song": {
                    "title": "Song One",
                    "author": "Artist A",
                    "key": "D",
                    "lead_sheet": first_song,
                },
            },
            {
                "position": 1,
                "preferred_key": None,
                "song": {
                    "title": "Song Two",
                    "author": "Artist B",
                    "key": "G",
                    "lead_sheet": second_song,
                },
            },
        ],
    }

    pdf_bytes = set_to_pdf_bytes(payload)
    reader = PdfReader(BytesIO(pdf_bytes))
    pages = [(page.extract_text() or "") for page in reader.pages]

    # Ensure first song spans more than one page.
    first_song_tail_page = _find_page_index(pages, "lyric line 44")
    assert first_song_tail_page >= 1

    # Next song should start only after the previous song is completely done.
    second_song_page = _find_page_index(pages, "SONG TWO")
    assert second_song_page > first_song_tail_page

    # Song title and author are rendered on separate lines.
    assert "Song Two - Artist B" not in pages[second_song_page]
    assert "Key:" not in pages[second_song_page]
    assert "Copyright (c)" not in pages[second_song_page]

    # No page before Song Two should end with a chord-only line.
    for idx in range(second_song_page):
        content_lines = _content_lines_without_footer(pages[idx])
        if not content_lines:
            continue
        assert not is_chord_dominant_line(content_lines[-1])


def test_pdf_renders_uppercase_underlined_title_with_author_on_next_line():
    payload = {
        "name": "Set",
        "songs": [
            {
                "position": 0,
                "preferred_key": None,
                "song": {
                    "title": "My Song",
                    "author": "Writer Name",
                    "key": "C",
                    "lead_sheet": "C   G\nline one",
                },
            }
        ],
    }

    pdf_bytes = set_to_pdf_bytes(payload)
    reader = PdfReader(BytesIO(pdf_bytes))
    page_text = reader.pages[0].extract_text() or ""

    assert "MY SONG" in page_text
    assert "Writer Name" in page_text
    assert "My Song - Writer Name" not in page_text
    assert "Key:" not in page_text
    assert "Copyright (c)" not in page_text


def test_phone_pdf_uses_phone_page_and_compact_title_style():
    payload = {
        "name": "Set",
        "songs": [
            {
                "position": 0,
                "preferred_key": None,
                "song": {
                    "title": "My Phone Song",
                    "author": "Writer Name",
                    "key": "C",
                    "lead_sheet": "C   G\nline one",
                },
            }
        ],
    }

    pdf_bytes = set_to_phone_pdf_bytes(payload)
    reader = PdfReader(BytesIO(pdf_bytes))
    page = reader.pages[0]
    page_text = page.extract_text() or ""

    mm_to_pt = 72 / 25.4
    assert abs(float(page.mediabox.width) - (76.47 * mm_to_pt)) < 0.5
    assert abs(float(page.mediabox.height) - (162.15 * mm_to_pt)) < 0.5
    assert "My Phone Song" in page_text
    assert "MY PHONE SONG" not in page_text
    assert "Key:" not in page_text
    assert "Copyright (c)" not in page_text


def test_phone_pdf_auto_scales_so_long_lines_are_not_truncated():
    long_line = (
        "This is a long lyric line for phone export and it should stay complete "
        "without being cut off at the end marker ENDMARKER123"
    )
    payload = {
        "name": "Set",
        "songs": [
            {
                "position": 0,
                "preferred_key": None,
                "song": {
                    "title": "Long Line Song",
                    "author": "Writer Name",
                    "key": "C",
                    "lead_sheet": long_line,
                },
            }
        ],
    }

    pdf_bytes = set_to_phone_pdf_bytes(payload)
    reader = PdfReader(BytesIO(pdf_bytes))
    page_text = reader.pages[0].extract_text() or ""

    assert long_line in page_text
    assert "ENDMARKER123" in page_text


def test_phone_preview_pages_match_transposed_export_content():
    payload = {
        "name": "Set",
        "songs": [
            {
                "position": 0,
                "preferred_key": "E",
                "song": {
                    "title": "Transposed Song",
                    "author": "Writer Name",
                    "key": "D",
                    "lead_sheet": "D      A/C#   Bm7    G\nlyric line",
                },
            }
        ],
    }

    pages = set_to_phone_preview_pages(payload)

    assert len(pages) == 1
    assert pages[0]["song_index"] == 1
    assert pages[0]["title"] == "Transposed Song"
    assert pages[0]["author"] == "Writer Name"
    assert pages[0]["lines"][0]["text"] == "E      B/D#   C#m7    A"
    assert pages[0]["lines"][0]["is_chord_line"] is True
    assert pages[0]["lines"][1]["text"] == "lyric line"
    assert pages[0]["lines"][1]["is_chord_line"] is False


def test_phone_preview_pages_include_blank_line_when_song_is_empty():
    payload = {
        "name": "Set",
        "songs": [
            {
                "position": 0,
                "preferred_key": None,
                "song": {
                    "title": "Empty Song",
                    "author": "",
                    "key": "C",
                    "lead_sheet": "",
                },
            }
        ],
    }

    pages = set_to_phone_preview_pages(payload)

    assert len(pages) == 1
    assert pages[0]["lines"] == [{"text": "", "is_chord_line": False}]
