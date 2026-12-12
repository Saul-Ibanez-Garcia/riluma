from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from dataclasses import replace
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QGraphicsPixmapItem, QGraphicsScene, QGraphicsTextItem

from riluma_backend.domain.timeline_models import (
    SpeedKeyframe,
    TimelineAsset,
    TimelineClip,
    TimelineDocument,
    TimelineTrack,
    TimelineTransition,
)
from riluma_desktop import live_timeline_monitor
from riluma_desktop.live_timeline_monitor import (
    LiveTimelineCompositor,
    build_live_layer_specs,
)


@pytest.fixture(scope="module")
def qapp():
    application = QApplication.instance() or QApplication([])
    yield application


def image_asset(asset_id: str, path: Path) -> TimelineAsset:
    image = QImage(100, 50, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.white)
    assert image.save(str(path))
    return TimelineAsset(asset_id, str(path), "image", 10.0, width=100, height=50)


def make_clip(
    clip_id: str,
    asset_id: str,
    track_id: str,
    *,
    start: float = 0.0,
    end: float = 5.0,
    enabled: bool = True,
    position_x: float = 0.0,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    opacity: float = 1.0,
) -> TimelineClip:
    return TimelineClip(
        clip_id, asset_id, track_id, start, 0.0, end,
        enabled=enabled,
        position_x=position_x,
        scale_x=scale_x,
        scale_y=scale_y,
        opacity=opacity,
    )


def test_live_layer_plan_respects_track_visibility_and_enabled_clips(tmp_path: Path):
    assets = (
        image_asset("image-a", tmp_path / "a.png"),
        image_asset("image-b", tmp_path / "b.png"),
        TimelineAsset("audio", str(tmp_path / "audio.wav"), "audio", 5.0),
    )
    video = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0,
        clips=(
            make_clip("clip-a", "image-a", "video-1"),
            make_clip("disabled", "image-a", "video-1", enabled=False),
        ),
    )
    overlay = TimelineTrack(
        "overlay-1", "Superposición", "overlay", 1,
        clips=(make_clip("clip-b", "image-b", "overlay-1"),),
    )
    audio = TimelineTrack(
        "audio-1", "Audio 1", "audio", 2,
        clips=(
            TimelineClip("audio-clip", "audio", "audio-1", 0.0, 0.0, 5.0),
        ),
    )
    hidden = TimelineTrack(
        "hidden", "Oculta", "video", 3, hidden=True,
        clips=(make_clip("hidden-clip", "image-b", "hidden"),),
    )
    document = TimelineDocument(
        "Composición", assets=assets,
        tracks=(video, overlay, audio, hidden),
    )

    specs = build_live_layer_specs(document)

    assert [spec.clip.clip_id for spec in specs] == [
        "clip-a", "clip-b", "audio-clip",
    ]
    assert [spec.visual for spec in specs] == [True, True, False]
    assert [spec.track.order for spec in specs] == [0, 1, 2]


def test_live_compositor_displays_simultaneous_image_layers_and_transforms(
    qapp, tmp_path: Path,
):
    asset_a = image_asset("image-a", tmp_path / "a.png")
    asset_b = image_asset("image-b", tmp_path / "b.png")
    clip_a = make_clip(
        "clip-a", "image-a", "video-1",
        position_x=120.0, scale_x=1.5, scale_y=0.75, opacity=0.4,
    )
    clip_b = make_clip("clip-b", "image-b", "overlay-1")
    document = TimelineDocument(
        "Capas", width=1920, height=1080,
        assets=(asset_a, asset_b),
        tracks=(
            TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip_a,)),
            TimelineTrack("overlay-1", "Overlay", "overlay", 1, (clip_b,)),
        ),
    )
    scene = QGraphicsScene()
    compositor = LiveTimelineCompositor(scene)

    try:
        compositor.set_document(document, position_seconds=1.0)

        layers = [
            item for item in scene.items()
            if isinstance(item, QGraphicsPixmapItem)
        ]
        assert len(layers) == 2
        assert all(item.isVisible() for item in layers)
        assert layers[0].zValue() > layers[1].zValue()

        layer_a = compositor._layers["clip-a"].item
        assert layer_a is not None
        assert layer_a.pos().x() == pytest.approx(1080.0)
        assert layer_a.pos().y() == pytest.approx(540.0)
        assert layer_a.transform().m11() == pytest.approx(28.8)
        assert layer_a.transform().m22() == pytest.approx(14.4)
        assert layer_a.opacity() == pytest.approx(0.4)

        compositor.preview_transform(
            "clip-a", 40.0, -20.0, 2.0, 2.0, 15.0, 0.8,
        )
        assert layer_a.pos().x() == pytest.approx(1000.0)
        assert layer_a.pos().y() == pytest.approx(520.0)
        assert layer_a.opacity() == pytest.approx(0.8)
    finally:
        compositor.close()


def test_live_compositor_updates_active_layers_after_seek(qapp, tmp_path: Path):
    first = image_asset("first", tmp_path / "first.png")
    second = image_asset("second", tmp_path / "second.png")
    first_clip = make_clip("first-clip", "first", "video-1", start=0.0, end=2.0)
    second_clip = make_clip("second-clip", "second", "video-1", start=2.0, end=5.0)
    document = TimelineDocument(
        "Secuencia", assets=(first, second),
        tracks=(
            TimelineTrack(
                "video-1", "Vídeo 1", "video", 0,
                (first_clip, second_clip),
            ),
        ),
    )
    compositor = LiveTimelineCompositor(QGraphicsScene())

    try:
        compositor.set_document(document, position_seconds=1.0)
        assert compositor.is_clip_active("first-clip")
        assert not compositor.is_clip_active("second-clip")
        assert compositor._layers["first-clip"].item.isVisible()
        assert not compositor._layers["second-clip"].item.isVisible()

        compositor.seek(3.0)
        assert not compositor.is_clip_active("first-clip")
        assert compositor.is_clip_active("second-clip")
        assert not compositor._layers["first-clip"].item.isVisible()
        assert compositor._layers["second-clip"].item.isVisible()
    finally:
        compositor.close()


def test_live_compositor_clock_advances_and_pauses_without_rendering(
    qapp, tmp_path: Path,
):
    asset = image_asset("image", tmp_path / "still.png")
    clip = make_clip("still-clip", "image", "video-1", end=4.0)
    document = TimelineDocument(
        "Reloj", assets=(asset,),
        tracks=(TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,)),),
    )
    scene = QGraphicsScene()
    compositor = LiveTimelineCompositor(scene)
    positions: list[float] = []
    compositor.position_changed.connect(positions.append)

    try:
        compositor.set_document(document)
        compositor.play()
        qapp.processEvents()
        from PySide6.QtTest import QTest
        QTest.qWait(100)
        compositor.pause()

        assert 0.0 < compositor.position < 1.0
        assert not compositor.is_playing
        assert positions
    finally:
        compositor.close()


def test_video_decoders_are_created_only_when_the_playhead_enters_a_clip(
    qapp, monkeypatch,
):
    class FakeSignal:
        def connect(self, callback):
            self.callback = callback

    class FakeAudioOutput:
        def __init__(self, _parent=None):
            self.volume = 1.0

        def setVolume(self, value):
            self.volume = value

        def deleteLater(self):
            pass

    class FakePlayer:
        class PlaybackState:
            PlayingState = 1

        instances = []

        def __init__(self, _parent=None):
            self.errorOccurred = FakeSignal()
            self._position = 0
            self._state = 0
            self.source = None
            self.instances.append(self)

        def setAudioOutput(self, output):
            self.audio_output = output

        def setVideoOutput(self, output):
            self.video_output = output

        def setSource(self, source):
            self.source = source

        def setPlaybackRate(self, rate):
            self.playback_rate = rate

        def position(self):
            return self._position

        def setPosition(self, value):
            self._position = value

        def playbackState(self):
            return self._state

        def play(self):
            self._state = self.PlaybackState.PlayingState

        def pause(self):
            self._state = 0

        def stop(self):
            self._state = 0

        def deleteLater(self):
            self.deleted = True

    monkeypatch.setattr(live_timeline_monitor, "QMediaPlayer", FakePlayer)
    monkeypatch.setattr(live_timeline_monitor, "QAudioOutput", FakeAudioOutput)

    asset = TimelineAsset(
        "video",
        "/tmp/video-source.mp4",
        "video",
        8.0,
        width=1920,
        height=1080,
    )
    clips = (
        make_clip("clip-a", "video", "video-1", start=0.0, end=2.0),
        make_clip("clip-b", "video", "video-1", start=3.0, end=5.0),
        make_clip("clip-c", "video", "video-1", start=6.0, end=8.0),
    )
    document = TimelineDocument(
        "Decodificación diferida",
        assets=(asset,),
        tracks=(TimelineTrack("video-1", "Vídeo", "video", 0, clips),),
    )
    compositor = LiveTimelineCompositor(QGraphicsScene())

    try:
        compositor.set_document(document, position_seconds=1.0)

        assert len(FakePlayer.instances) == 1
        assert compositor._layers["clip-a"].player is not None
        assert compositor._layers["clip-b"].player is None
        assert compositor._layers["clip-c"].player is None
        assert compositor._active_layer_ids == {"clip-a"}

        compositor.seek(4.0)

        assert len(FakePlayer.instances) == 2
        assert compositor._layers["clip-a"].player is None
        assert FakePlayer.instances[0].deleted
        assert compositor._layers["clip-b"].player is FakePlayer.instances[1]
        assert compositor._layers["clip-c"].player is None
        assert compositor._active_layer_ids == {"clip-b"}
        assert not compositor._layers["clip-a"].active
        assert compositor._layers["clip-b"].active
    finally:
        compositor.close()



def test_live_monitor_includes_overlay_titles_and_subtitles(qapp):
    title = TimelineAsset(
        "title", "", "text", 4.0,
        text_content="Título en vivo", font_size=68, font_color="#FFFFFF",
    )
    subtitle = TimelineAsset(
        "subtitle", "", "text", 4.0,
        text_content="Subtítulo en vivo", font_size=42,
        background_color="#000000",
    )
    title_clip = TimelineClip("title-clip", "title", "overlay-1", 0, 0, 4)
    subtitle_clip = TimelineClip("subtitle-clip", "subtitle", "subtitle-1", 0, 0, 4)
    document = TimelineDocument(
        "Texto en vivo", width=1280, height=720,
        assets=(title, subtitle),
        tracks=(
            TimelineTrack("overlay-1", "Títulos", "overlay", 0, (title_clip,)),
            TimelineTrack("subtitle-1", "Subtítulos", "subtitle", 1, (subtitle_clip,)),
        ),
    )

    specs = build_live_layer_specs(document)
    assert [spec.clip.clip_id for spec in specs] == ["title-clip", "subtitle-clip"]
    assert all(spec.visual for spec in specs)

    scene = QGraphicsScene()
    compositor = LiveTimelineCompositor(scene, qapp)
    compositor.set_document(document)
    compositor.seek(1.0)
    items = [item for item in scene.items() if isinstance(item, QGraphicsTextItem)]

    assert len(items) == 2
    assert all(item.isVisible() for item in items)
    assert {item.toPlainText() for item in items} == {
        "Título en vivo", "Subtítulo en vivo",
    }
    compositor.close()



def test_live_monitor_fades_in_the_incoming_clip_during_crossfade(qapp, tmp_path: Path):
    outgoing_asset = image_asset("image-a", tmp_path / "fade-a.png")
    incoming_asset = image_asset("image-b", tmp_path / "fade-b.png")
    outgoing = make_clip("clip-a", "image-a", "video-1", start=0.0, end=5.0)
    incoming = make_clip("clip-b", "image-b", "video-1", start=4.0, end=9.0)
    transition = TimelineTransition("transition-1", "clip-a", "clip-b", duration_seconds=1.0)
    track = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0, clips=(outgoing, incoming),
    )
    document = TimelineDocument(
        "Disolución", width=1280, height=720,
        assets=(outgoing_asset, incoming_asset),
        tracks=(track,), transitions=(transition,),
    )
    scene = QGraphicsScene()
    compositor = LiveTimelineCompositor(scene, qapp)
    try:
        compositor.set_document(document)

        compositor.seek(4.0)
        assert compositor._layers["clip-b"].item.opacity() == pytest.approx(0.0)
        compositor.seek(4.5)
        assert compositor._layers["clip-b"].item.opacity() == pytest.approx(0.5)
        compositor.seek(5.0)
        assert compositor._layers["clip-b"].item.opacity() == pytest.approx(1.0)
    finally:
        compositor.close()

def test_live_monitor_applies_clip_and_track_audio_gain(qapp, monkeypatch):
    class FakeSignal:
        def connect(self, callback):
            self.callback = callback

    class FakeAudioOutput:
        instances = []

        def __init__(self, _parent=None):
            self.volume = 1.0
            self.instances.append(self)

        def setVolume(self, value):
            self.volume = value

        def deleteLater(self):
            pass

    class FakePlayer:
        class PlaybackState:
            PlayingState = 1

        def __init__(self, _parent=None):
            self.errorOccurred = FakeSignal()
            self._position = 0
            self._state = 0

        def setAudioOutput(self, output):
            self.audio_output = output

        def setVideoOutput(self, output):
            self.video_output = output

        def setSource(self, source):
            self.source = source

        def setPlaybackRate(self, rate):
            self.playback_rate = rate

        def position(self):
            return self._position

        def setPosition(self, value):
            self._position = value

        def playbackState(self):
            return self._state

        def play(self):
            self._state = self.PlaybackState.PlayingState

        def pause(self):
            self._state = 0

        def stop(self):
            self._state = 0

        def deleteLater(self):
            pass

    monkeypatch.setattr(live_timeline_monitor, "QMediaPlayer", FakePlayer)
    monkeypatch.setattr(live_timeline_monitor, "QAudioOutput", FakeAudioOutput)

    asset = TimelineAsset(
        "video", "/tmp/audio-preview-video.mp4", "video", 4.0,
        width=1920, height=1080,
    )
    clip = TimelineClip(
        "video-clip", "video", "video-1", 0.0, 0.0, 4.0,
        volume=0.5, fade_in_seconds=1.0, fade_out_seconds=1.0,
    )
    track = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0, (clip,), volume=0.4,
    )
    document = TimelineDocument("Audio en vivo", assets=(asset,), tracks=(track,))
    compositor = LiveTimelineCompositor(QGraphicsScene(), qapp)

    try:
        compositor.set_document(document, position_seconds=0.5)
        layer = compositor._layers["video-clip"]
        assert layer.audio_output.volume == pytest.approx(0.1)

        compositor.seek(2.0)
        assert layer.audio_output.volume == pytest.approx(0.2)

        compositor.seek(3.5)
        assert layer.audio_output.volume == pytest.approx(0.1)

        muted_track = replace(track, muted=True)
        muted_document = replace(document, tracks=(muted_track,))
        compositor.set_document(muted_document, position_seconds=2.0)
        assert compositor._layers["video-clip"].audio_output.volume == 0.0
    finally:
        compositor.close()

def test_live_monitor_applies_ducking_around_narration_intervals(qapp, monkeypatch):
    class FakeSignal:
        def connect(self, callback):
            self.callback = callback

    class FakeAudioOutput:
        def __init__(self, _parent=None):
            self.volume = 1.0

        def setVolume(self, value):
            self.volume = value

        def deleteLater(self):
            pass

    class FakePlayer:
        class PlaybackState:
            PlayingState = 1

        def __init__(self, _parent=None):
            self.errorOccurred = FakeSignal()
            self._position = 0
            self._state = 0

        def setAudioOutput(self, output):
            self.audio_output = output

        def setVideoOutput(self, _output):
            pass

        def setSource(self, _source):
            pass

        def setPlaybackRate(self, _rate):
            pass

        def position(self):
            return self._position

        def setPosition(self, value):
            self._position = value

        def playbackState(self):
            return self._state

        def play(self):
            self._state = self.PlaybackState.PlayingState

        def pause(self):
            self._state = 0

        def stop(self):
            self._state = 0

        def deleteLater(self):
            pass

    monkeypatch.setattr(live_timeline_monitor, "QMediaPlayer", FakePlayer)
    monkeypatch.setattr(live_timeline_monitor, "QAudioOutput", FakeAudioOutput)

    music_asset = TimelineAsset("music", "/tmp/music.wav", "audio", 8.0)
    voice_asset = TimelineAsset("voice", "/tmp/voice.wav", "audio", 8.0)
    music_clip = TimelineClip("music-clip", "music", "music-track", 0.0, 0.0, 4.0)
    voice_clip = TimelineClip("voice-clip", "voice", "voice-track", 1.0, 0.0, 2.0)
    music_track = TimelineTrack(
        "music-track", "Música", "audio", 0, (music_clip,),
        audio_role="music",
        ducking_enabled=True,
        ducking_attenuation_db=12.0,
        ducking_attack_ms=200,
        ducking_release_ms=400,
    )
    voice_track = TimelineTrack(
        "voice-track", "Voz", "audio", 1, (voice_clip,), audio_role="voice",
    )
    document = TimelineDocument(
        "Ducking en vivo",
        assets=(music_asset, voice_asset),
        tracks=(music_track, voice_track),
    )
    compositor = LiveTimelineCompositor(QGraphicsScene(), qapp)

    try:
        compositor.set_document(document, position_seconds=0.0)
        music_layer = compositor._layers["music-clip"]
        target_gain = 10.0 ** (-12.0 / 20.0)
        assert music_layer.audio_output.volume == pytest.approx(1.0)

        compositor.seek(0.9)
        assert music_layer.audio_output.volume == pytest.approx(
            1.0 - ((1.0 - target_gain) * 0.5),
        )

        compositor.seek(1.5)
        assert music_layer.audio_output.volume == pytest.approx(target_gain)

        compositor.seek(3.2)
        assert music_layer.audio_output.volume == pytest.approx(
            target_gain + ((1.0 - target_gain) * 0.5),
        )
    finally:
        compositor.close()



def test_live_monitor_maps_variable_speed_to_source_time(qapp):
    clip = TimelineClip(
        "speed-clip", "video", "video-1", 3.0, 1.0, 11.0,
        speed_keyframes=(
            SpeedKeyframe(0.0, 1.0),
            SpeedKeyframe(10.0, 2.0),
        ),
    )
    document = TimelineDocument(
        "Curva en vivo",
        assets=(TimelineAsset("video", "/tmp/speed-live.mp4", "video", 12.0),),
        tracks=(TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,)),),
    )
    compositor = LiveTimelineCompositor(QGraphicsScene(), qapp)
    try:
        compositor.set_document(document)
        source_offset = 5.0
        timeline_position = (
            clip.timeline_start + clip.timeline_time_at_source_offset(source_offset)
        )
        assert compositor._clip_source_time(clip, timeline_position) == pytest.approx(
            clip.source_start + source_offset,
            abs=1e-6,
        )
    finally:
        compositor.close()
