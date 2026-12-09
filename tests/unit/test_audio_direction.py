from __future__ import annotations

from audio_direction import MusicDuckingProfile, recommend_music_ducking


def _words(gap: float) -> list[dict[str, object]]:
    words = []
    cursor = 0.0
    for index in range(8):
        words.append({"word": f"palabra{index}", "start": cursor, "end": cursor + 0.22})
        cursor += 0.22 + gap
    return words


def test_missing_or_insufficient_transcript_keeps_legacy_profile() -> None:
    profile = recommend_music_ducking(None)
    assert profile == MusicDuckingProfile()
    assert recommend_music_ducking([{"word": "hola", "start": 0.0, "end": 0.4}]) == MusicDuckingProfile()


def test_dense_narration_keeps_music_ducked_longer() -> None:
    profile = recommend_music_ducking(_words(0.025))
    assert profile.basis == "whisper_timestamps"
    assert profile.words_analyzed == 8
    assert profile.release_ms > 400
    assert profile.attack_ms == 16
    assert profile.ratio > 4.4
    assert profile.median_pause_ms == 25


def test_expressive_pauses_allow_music_to_recover_faster() -> None:
    dense = recommend_music_ducking(_words(0.025))
    expressive = recommend_music_ducking(_words(0.42))
    assert expressive.basis == "whisper_timestamps"
    assert expressive.release_ms < dense.release_ms
    assert expressive.attack_ms == 26
    assert expressive.words_per_second < dense.words_per_second


def test_invalid_and_non_finite_word_timestamps_are_ignored() -> None:
    words = _words(0.1) + [
        {"word": "nan", "start": float("nan"), "end": 99},
        {"word": "bad", "start": "invalid", "end": 100},
        {"word": "empty" , "start": 10, "end": 10},
        {"word": "", "start": 11, "end": 12},
    ]
    profile = recommend_music_ducking(words)
    assert profile.basis == "whisper_timestamps"
    assert profile.words_analyzed == 8


def test_profile_is_bounded_for_extreme_speech_cadence() -> None:
    words = [
        {"word": f"w{i}", "start": i * 0.05, "end": i * 0.05 + 0.04}
        for i in range(20)
    ]
    profile = recommend_music_ducking(words)
    assert 260 <= profile.release_ms <= 520
    assert 4.2 <= profile.ratio <= 5.8
    assert 0.018 <= profile.threshold <= 0.026
    assert profile.attack_ms in {16, 26}


def test_profile_summary_contains_no_recognized_words() -> None:
    profile = recommend_music_ducking(_words(0.1)).to_mapping()
    assert "word" not in profile
    assert profile["basis"] == "whisper_timestamps"
