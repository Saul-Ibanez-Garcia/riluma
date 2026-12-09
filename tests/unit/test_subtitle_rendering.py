from pathlib import Path

import pytest

from subtitle_rendering import (
    SUBTITLE_STYLE_PRESETS,
    _ass_escape,
    _format_subtitle_caption,
    _format_subtitle_word,
    _is_attention_word,
    _subtitle_header,
    create_ass,
    create_ass_from_manual_lines,
    create_ass_from_srt,
)


def test_ass_escape_prevents_override_tags_and_newlines():
    assert _ass_escape(" hola{\\b1}\nmundo ") == r"hola\{\\b1\} mundo"


def test_subtitle_word_formatting_applies_uppercase_and_keyword_highlight():
    assert _is_attention_word("extraordinario") is True
    assert _is_attention_word("y") is False
    assert "IMPACTO" in _format_subtitle_word("impacto", "Punchline")
    assert r"{\c" in _format_subtitle_word("importante", "Palabra clave")
    assert _format_subtitle_word("hola", "Clásico") == "hola"


def test_subtitle_caption_formats_word_highlight_and_karaoke():
    rendered = _format_subtitle_caption("La palabra clave", "Karaoke", 1.0)
    assert rendered.count(r"{\k") == 3
    assert "palabra" in rendered
    plain = _format_subtitle_caption("Hola mundo", "Clásico", None)
    assert r"{\k" not in plain


def test_header_scales_and_positions_style():
    header = _subtitle_header(width=720, height=1280, font_scale=1.0, position="Arriba", style="Viral Pop")
    assert "PlayResX: 720" in header
    assert "PlayResY: 1280" in header
    assert "Alignment" in header


def test_create_ass_emits_word_timed_karaoke_and_escapes_text(tmp_path: Path):
    destination = tmp_path / "subtitles.ass"
    create_ass([
        {"start": 0.0, "end": 0.4, "word": "Hola"},
        {"start": 0.4, "end": 0.8, "word": "{mundo}"},
    ], destination)
    content = destination.read_text(encoding="utf-8-sig")
    assert "[Script Info]" in content
    assert r"{\k40}" in content
    assert r"\{mundo\}" in content


def test_create_ass_splits_long_pauses_and_rejects_invalid_words(tmp_path: Path):
    destination = tmp_path / "subtitles.ass"
    create_ass([
        {"start": 0, "end": 0.2, "word": "Uno"},
        {"start": 2, "end": 2.2, "word": "Dos"},
    ], destination, style="Clásico")
    content = destination.read_text(encoding="utf-8-sig")
    assert content.count("Dialogue:") == 2
    with pytest.raises(RuntimeError, match="No hay palabras"):
        create_ass([{"start": "bad", "end": 1, "word": ""}], destination)


def test_create_ass_from_srt_converts_and_clamps_cues(tmp_path: Path):
    srt = tmp_path / "source.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nHola &amp; mundo\n", encoding="utf-8")
    output = tmp_path / "converted.ass"
    create_ass_from_srt(srt, 1.0, output)
    content = output.read_text(encoding="utf-8-sig")
    assert "Hola" in content and "&" in content and "mundo" in content
    assert "0:00:01.00" in content


def test_create_ass_from_srt_rejects_wrong_path_and_empty_cues(tmp_path: Path):
    with pytest.raises(RuntimeError, match="SRT existente"):
        create_ass_from_srt(tmp_path / "missing.srt", 3, tmp_path / "x.ass")
    source = tmp_path / "empty-cue.srt"
    source.write_text("1\n00:00:00,000 --> 00:00:01,000\n", encoding="utf-8")
    with pytest.raises(RuntimeError):
        create_ass_from_srt(source, 3, tmp_path / "x.ass")


def test_create_ass_from_manual_lines_distributes_time_and_requires_text(tmp_path: Path):
    output = tmp_path / "manual.ass"
    create_ass_from_manual_lines("Primera frase\n\nSegunda frase", 4.0, output, style="Clásico")
    content = output.read_text(encoding="utf-8-sig")
    assert content.count("Dialogue:") == 2
    assert "Primera" in content and "Segunda" in content
    with pytest.raises(RuntimeError, match="al menos una frase"):
        create_ass_from_manual_lines("\n  ", 3, output)


def test_preset_table_has_required_style_parameters():
    assert "Karaoke" in SUBTITLE_STYLE_PRESETS
    assert SUBTITLE_STYLE_PRESETS["Viral Pop"]["uppercase"] is True


def test_every_registered_subtitle_preset_generates_an_ass_preview(tmp_path: Path):
    expected = {
        "Karaoke", "NeoVerde", "Clásico", "Minimalista", "Caja sólida", "Neón",
        "Impacto", "Pastel", "Viral Pop", "Palabra clave", "Punchline", "Reacción",
    }
    assert set(SUBTITLE_STYLE_PRESETS) == expected
    for style in SUBTITLE_STYLE_PRESETS:
        destination = tmp_path / f"{style.replace(' ', '_')}.ass"
        create_ass_from_manual_lines("ESTO CAMBIA TODO", 2.5, destination, style=style)
        rendered = destination.read_text(encoding="utf-8-sig")
        assert "[V4+ Styles]" in rendered
        assert "Style: Dynamic" in rendered
        assert "Dialogue:" in rendered
