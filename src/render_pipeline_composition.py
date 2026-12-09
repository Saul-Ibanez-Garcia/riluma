#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fachada de compatibilidad para los componentes de composición del render."""
from render_pipeline_filters import build_audio_filter_parts, build_video_filter_parts
from render_pipeline_final import render_final_composition
from render_pipeline_join import calculate_join_timing, join_rendered_segments, should_use_xfade

__all__ = [
    "build_audio_filter_parts", "build_video_filter_parts", "calculate_join_timing",
    "join_rendered_segments", "render_final_composition", "should_use_xfade",
]
