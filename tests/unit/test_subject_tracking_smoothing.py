from __future__ import annotations

import subject_tracking


def test_time_aware_smoothing_reduces_jitter_without_leaving_normalized_bounds() -> None:
    centers = [(0.50, 0.50), (0.82, 0.50), (0.48, 0.50), (0.80, 0.50), (0.51, 0.50)]
    confidences = [0.9] * len(centers)
    fractions = [0.0, 0.2, 0.4, 0.6, 0.8]
    result = subject_tracking._smooth_subject_centers(centers, confidences, fractions, 2.0)
    raw_variation = sum(abs(right[0] - left[0]) for left, right in zip(centers, centers[1:]))
    smooth_variation = sum(abs(right[0] - left[0]) for left, right in zip(result, result[1:]))
    assert smooth_variation < raw_variation
    assert all(0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 for x, y in result)


def test_time_aware_smoothing_uses_real_sample_spacing_and_preserves_motion_direction() -> None:
    centers = [(0.2, 0.5), (0.4, 0.5), (0.65, 0.5)]
    result = subject_tracking._smooth_subject_centers(
        centers, [0.9, 0.9, 0.9], [0.0, 0.1, 0.8], 4.0,
    )
    assert result[0][0] == 0.2
    assert result[0][0] < result[1][0] < result[2][0]
