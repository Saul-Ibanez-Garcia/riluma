from __future__ import annotations

from subtitle_timing import analyze_srt_timing


def test_srt_analysis_warns_for_fast_reading_speed_on_mobile() -> None:
    srt = (
        '1\n00:00:00,000 --> 00:00:01,000\n'
        'Esta frase contiene demasiadas palabras para leerla a tiempo\n'
    )
    warnings = analyze_srt_timing(srt)
    assert any('caracteres por segundo' in warning for warning in warnings)


def test_srt_analysis_warns_when_caption_uses_more_than_two_lines() -> None:
    srt = (
        '1\n00:00:00,000 --> 00:00:03,000\n'
        'Primera línea\nSegunda línea\nTercera línea\n'
    )
    warnings = analyze_srt_timing(srt)
    assert any('más de 2 líneas' in warning for warning in warnings)


def test_srt_analysis_keeps_concise_two_line_captions_warning_free() -> None:
    srt = (
        '1\n00:00:00,000 --> 00:00:02,000\n'
        'Una frase\npara el Reel\n'
    )
    assert analyze_srt_timing(srt) == []
