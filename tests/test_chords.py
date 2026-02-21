from app.utils.chords import transpose_song_chords


def test_transpose_lead_sheet_keeps_lyrics_and_transposes_chords():
    lead_sheet = (
        "D      A/C#   Bm7    G\n"
        "This is a lyric line\n"
        "Em7    A     D\n"
        "Another lyric line"
    )

    result = transpose_song_chords(lead_sheet, from_key="D", to_key="E")
    lines = result.splitlines()

    assert lines[0] == "E      B/D#   C#m7    A"
    assert lines[1] == "This is a lyric line"
    assert lines[2] == "F#m7    B     E"
    assert lines[3] == "Another lyric line"
