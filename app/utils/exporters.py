import os
from io import BytesIO

from .chords import is_chord_dominant_line, transpose_song_chords


def _song_lead_sheet(song: dict) -> str:
    lead_sheet = song.get("lead_sheet")
    if lead_sheet is not None:
        return lead_sheet

    chords = song.get("chords") or ""
    lyrics = song.get("lyrics") or ""
    if chords and lyrics and chords != lyrics:
        return f"{chords}\n\n{lyrics}"
    return lyrics or chords


def _rendered_lead_sheet_for_item(item: dict) -> str:
    song = item.get("song", {})
    source_text = _song_lead_sheet(song)
    preferred_key = item.get("preferred_key")
    source_key = song.get("key")
    if preferred_key and source_key and preferred_key != source_key:
        return transpose_song_chords(source_text, source_key, preferred_key)
    return source_text


def set_to_phone_preview_pages(worship_set: dict) -> list[dict]:
    pages: list[dict] = []
    for idx, item in enumerate(worship_set.get("songs", []), start=1):
        song = item.get("song", {})
        lead_sheet = _rendered_lead_sheet_for_item(item)
        source_key = song.get("key")
        base_key = item.get("preferred_key") or source_key or ""
        lines = [
            {
                "text": line,
                "is_chord_line": is_chord_dominant_line(line),
            }
            for line in lead_sheet.splitlines()
        ]
        if not lines:
            lines.append({"text": "", "is_chord_line": False})

        pages.append(
            {
                "song_index": idx,
                "song_id": song.get("id"),
                "title": song.get("title", "Untitled"),
                "author": (song.get("author") or "").strip(),
                "base_key": base_key,
                "base_lead_sheet": lead_sheet,
                "youtube_url": song.get("youtube_url"),
                "lines": lines,
            }
        )
    return pages


def set_to_docx_bytes(worship_set: dict) -> bytes:
    try:
        from docx import Document
        from docx.shared import Pt, RGBColor
        from docx.oxml.shared import OxmlElement
        from docx.oxml.ns import qn
    except ImportError as exc:
        raise RuntimeError("python-docx is required for Word export") from exc

    def add_hyperlink(paragraph, url, text):
        part = paragraph.part
        r_id = part.relate_to(url, 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink', is_external=True)
        hyperlink = OxmlElement('w:hyperlink')
        hyperlink.set(qn('r:id'), r_id)
        new_run = OxmlElement('w:r')
        rPr = OxmlElement('w:rPr')
        u = OxmlElement('w:u')
        u.set(qn('w:val'), 'single')
        rPr.append(u)
        color = OxmlElement('w:color')
        color.set(qn('w:val'), '0000FF')
        rPr.append(color)
        new_run.append(rPr)
        new_run.text = text
        hyperlink.append(new_run)
        paragraph._element.append(hyperlink)
        return hyperlink

    doc = Document()
    title_font_size = 14

    for idx, item in enumerate(worship_set.get("songs", [])):
        if idx > 0:
            doc.add_page_break()

        song = item.get("song", {})
        title = song.get("title", "Untitled")
        author = (song.get("author") or "").strip()
        youtube_url = song.get("youtube_url")

        p = doc.add_paragraph()
        title_run = p.add_run(str(title).upper())
        title_run.bold = True
        title_run.underline = True
        title_run.font.size = Pt(title_font_size)

        if author:
            p = doc.add_paragraph()
            author_run = p.add_run(author)
            author_run.bold = False
            author_run.font.size = Pt(11)

        if youtube_url:
            p = doc.add_paragraph()
            add_hyperlink(p, youtube_url, youtube_url)

        lead_sheet = _rendered_lead_sheet_for_item(item)
        for line in lead_sheet.splitlines():
            p = doc.add_paragraph(line)
            if is_chord_dominant_line(line):
                p.runs[0].bold = True
            p.style.font.size = Pt(11)

    buffer = BytesIO()
    doc.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()


def _set_to_pdf_bytes_with_layout(
    worship_set: dict,
    *,
    page_size: tuple[float, float],
    margins: tuple[float, float, float, float],
    base_font_size: int,
    title_font_size: int,
    footer_font_size: int,
    line_height: int,
    title_line_height: int,
    uppercase_title: bool,
    underline_title: bool,
    auto_scale_body_per_song: bool = False,
    min_song_font_size: float | None = None,
    max_song_font_size: float | None = None,
) -> bytes:
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen import canvas
    except ImportError as exc:
        raise RuntimeError("reportlab is required for PDF export") from exc

    buffer = BytesIO()
    page_width, page_height = page_size
    pdf = canvas.Canvas(buffer, pagesize=page_size)
    top_margin, bottom_margin, left_margin, right_margin = margins
    y = page_height - top_margin
    max_line_width = page_width - left_margin - right_margin

    header_font = "Helvetica-Bold"
    body_font = "Helvetica"
    chord_font = header_font
    arial_regular_path = os.getenv("ARIAL_TTF_PATH", r"C:\Windows\Fonts\arial.ttf")
    arial_bold_path = os.getenv("ARIAL_BOLD_TTF_PATH", r"C:\Windows\Fonts\arialbd.ttf")

    if os.path.exists(arial_regular_path) and os.path.exists(arial_bold_path):
        pdfmetrics.registerFont(TTFont("Arial", arial_regular_path))
        pdfmetrics.registerFont(TTFont("Arial-Bold", arial_bold_path))
        header_font = "Arial-Bold"
        body_font = "Arial"
        chord_font = header_font

    def trim_line_to_width(line: str, font_name: str, font_size: float) -> str:
        if not line:
            return line
        if pdfmetrics.stringWidth(line, font_name, font_size) <= max_line_width:
            return line

        trimmed = line
        while trimmed and pdfmetrics.stringWidth(trimmed, font_name, font_size) > max_line_width:
            trimmed = trimmed[:-1]
        return trimmed

    def fit_font_size_for_song(lines: list[str], default_size: float) -> float:
        if not auto_scale_body_per_song:
            return default_size

        non_empty_lines = [line for line in lines if line.strip()]
        if not non_empty_lines:
            return default_size

        max_width = 0.0
        for line in non_empty_lines:
            font_name = chord_font if is_chord_dominant_line(line) else body_font
            line_width = pdfmetrics.stringWidth(line, font_name, default_size)
            if line_width > max_width:
                max_width = line_width

        if max_width <= 0:
            return default_size

        # Keep a small safety buffer so width checks are stable across fonts/rendering.
        scaled_size = default_size * (max_line_width / max_width) * 0.98
        min_size = min_song_font_size if min_song_font_size is not None else default_size
        max_size = max_song_font_size if max_song_font_size is not None else default_size
        return max(min_size, min(max_size, scaled_size))

    def ensure_room_for_line(
        current_y: float,
        *,
        single_line_height: float,
        needed_lines: int = 1,
    ) -> float:
        if current_y >= (bottom_margin + (single_line_height * needed_lines)):
            return current_y
        pdf.showPage()
        return page_height - top_margin

    def ensure_room_for_space(current_y: float, needed_height: float) -> float:
        if current_y >= (bottom_margin + needed_height):
            return current_y
        pdf.showPage()
        return page_height - top_margin

    items = worship_set.get("songs", [])
    for idx, item in enumerate(items):
        if idx > 0:
            pdf.showPage()
            y = page_height - top_margin

        song = item.get("song", {})
        title = song.get("title", "Untitled")
        author = (song.get("author") or "").strip()
        youtube_url = song.get("youtube_url")
        lead_sheet = _rendered_lead_sheet_for_item(item)
        lines = lead_sheet.splitlines()

        song_body_font_size = fit_font_size_for_song(lines, float(base_font_size))
        song_title_font_size = (
            song_body_font_size if auto_scale_body_per_song else float(title_font_size)
        )
        song_line_height = (
            max(6, int(round(song_body_font_size * 1.35)))
            if auto_scale_body_per_song
            else line_height
        )
        song_title_line_height = (
            max(song_line_height, int(round(song_title_font_size * 1.35)))
            if auto_scale_body_per_song
            else title_line_height
        )

        needed_height = song_title_line_height + (song_line_height if author else 0)
        y = ensure_room_for_space(y, needed_height=needed_height)
        title_text = str(title).upper() if uppercase_title else str(title)
        rendered_title = trim_line_to_width(title_text, header_font, song_title_font_size)
        pdf.setFont(header_font, song_title_font_size)
        pdf.drawString(left_margin, y, rendered_title)
        if underline_title:
            title_width = pdfmetrics.stringWidth(rendered_title, header_font, song_title_font_size)
            pdf.line(left_margin, y - 1, left_margin + title_width, y - 1)
        y -= song_title_line_height

        if author:
            pdf.setFont(body_font, song_body_font_size)
            pdf.drawString(
                left_margin,
                y,
                trim_line_to_width(author, body_font, song_body_font_size),
            )
            y -= song_line_height

        if youtube_url:
            y = ensure_room_for_line(y, single_line_height=song_line_height)
            pdf.setFont(body_font, footer_font_size)
            pdf.setFillColorRGB(0, 0, 1)
            pdf.drawString(left_margin, y, trim_line_to_width(youtube_url, body_font, footer_font_size))
            pdf.linkURL(youtube_url, (left_margin, y - 2, left_margin + pdfmetrics.stringWidth(youtube_url, body_font, footer_font_size), y + footer_font_size + 2), relative=0)
            pdf.setFillColorRGB(0, 0, 0)
            y -= song_line_height

        idx_line = 0
        while idx_line < len(lines):
            line = lines[idx_line]
            is_chord_line = is_chord_dominant_line(line)

            # Keep a chord line with its following lyric line on the same page.
            needed_lines = 1
            if (
                is_chord_line
                and idx_line + 1 < len(lines)
                and lines[idx_line + 1].strip()
                and not is_chord_dominant_line(lines[idx_line + 1])
            ):
                needed_lines = 2

            y = ensure_room_for_line(
                y,
                single_line_height=song_line_height,
                needed_lines=needed_lines,
            )

            font_name = chord_font if is_chord_line else body_font
            pdf.setFont(font_name, song_body_font_size)
            pdf.drawString(
                left_margin,
                y,
                trim_line_to_width(line, font_name, song_body_font_size),
            )
            y -= song_line_height
            idx_line += 1

    pdf.save()
    buffer.seek(0)
    return buffer.getvalue()


def set_to_pdf_bytes(worship_set: dict) -> bytes:
    from reportlab.lib.pagesizes import A4

    return _set_to_pdf_bytes_with_layout(
        worship_set,
        page_size=A4,
        margins=(40, 24, 36, 36),
        base_font_size=11,
        title_font_size=14,
        footer_font_size=8,
        line_height=14,
        title_line_height=18,
        uppercase_title=True,
        underline_title=True,
        auto_scale_body_per_song=False,
    )


def set_to_phone_pdf_bytes(worship_set: dict) -> bytes:
    try:
        from reportlab.lib.units import mm
    except ImportError as exc:
        raise RuntimeError("reportlab is required for PDF export") from exc

    return _set_to_pdf_bytes_with_layout(
        worship_set,
        page_size=(76.47 * mm, 162.15 * mm),
        margins=(5 * mm, 3 * mm, 3 * mm, 3 * mm),
        base_font_size=11,
        title_font_size=11,
        footer_font_size=8,
        line_height=13,
        title_line_height=13,
        uppercase_title=False,
        underline_title=False,
        auto_scale_body_per_song=True,
        min_song_font_size=3.0,
        max_song_font_size=13.0,
    )
