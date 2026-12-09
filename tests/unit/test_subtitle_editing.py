from pathlib import Path

import pytest

from subtitle_editing import DEFAULT_SAMPLE_TEXT, read_srt, sample_text, save_srt

VALID_SRT = "1\n00:00:00,000 --> 00:00:01,000\nHola mundo\n"


def test_read_srt_accepts_utf8_and_cp1252(tmp_path: Path):
    utf = tmp_path / "utf.srt"
    utf.write_text(VALID_SRT, encoding="utf-8-sig")
    assert "Hola mundo" in read_srt(utf)
    latin = tmp_path / "latin.srt"
    latin.write_bytes("1\n00:00:00,000 --> 00:00:01,000\nCafé\n".encode("cp1252"))
    assert "Café" in read_srt(latin)


def test_read_srt_rejects_invalid_content(tmp_path: Path):
    source = tmp_path / "bad.srt"
    source.write_text("not a subtitle", encoding="utf-8")
    with pytest.raises(RuntimeError):
        read_srt(source)


def test_save_srt_normalizes_extension_and_prevents_overwrite(tmp_path: Path):
    output, warnings = save_srt(VALID_SRT, tmp_path / "captions.txt")
    assert output.suffix == ".srt"
    assert "Hola mundo" in output.read_text(encoding="utf-8")
    assert isinstance(warnings, list)
    with pytest.raises(RuntimeError, match="ya existe"):
        save_srt(VALID_SRT, output)


def test_save_srt_rejects_invalid_document(tmp_path: Path):
    with pytest.raises(RuntimeError):
        save_srt("", tmp_path / "empty.srt")


def test_sample_text_supports_manual_srt_and_fallback(tmp_path: Path):
    assert sample_text("Texto manual", "Primera línea\nSegunda", "", "Karaoke") == "Primera línea"
    source = tmp_path / "sample.srt"
    source.write_text(VALID_SRT, encoding="utf-8")
    assert sample_text("Archivo SRT", "", str(source), "Karaoke") == "Hola mundo"
    assert sample_text("unknown", "", "", "Punchline") == DEFAULT_SAMPLE_TEXT["Punchline"]


def test_every_subtitle_style_has_a_specific_preview_sample():
    from subtitle_rendering import SUBTITLE_STYLE_PRESETS

    assert set(DEFAULT_SAMPLE_TEXT) == set(SUBTITLE_STYLE_PRESETS)
    assert all(DEFAULT_SAMPLE_TEXT[style].strip() for style in SUBTITLE_STYLE_PRESETS)
