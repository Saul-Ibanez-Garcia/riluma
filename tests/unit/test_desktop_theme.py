from pathlib import Path
import re


def test_desktop_theme_uses_reference_lavender_purple_and_teal_palette() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "src" / "riluma_desktop" / "main.py").read_text(encoding="utf-8")
    stylesheet = source.split('APP_STYLESHEET = """', 1)[1].split('"""', 1)[0]
    for color in ("#FAFAFE", "#FFFFFF", "#786FDE", "#48C9C2", "#F3F1FB", "#E7E4F0"):
        assert color in stylesheet
    assert "#2563eb" not in stylesheet.lower()


def test_desktop_theme_only_adds_semantic_color_targets_to_existing_actions() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "src" / "riluma_desktop" / "main.py").read_text(encoding="utf-8")
    assert 'self.add_button.setObjectName("addFilesButton")' in source
    assert 'self.advanced_button.setObjectName("advancedButton")' in source
    # Preserve the existing controls and layout; do not introduce navigation/cards.
    assert 'QTableWidget(0, 2)' in source
    assert 'self.generate_button = QPushButton("Generar video")' in source
    assert 'root.setContentsMargins(26, 24, 26, 20)' in source


def _relative_luminance(hex_color: str) -> float:
    channels = [int(hex_color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4 for channel in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast_ratio(foreground: str, background: str) -> float:
    high, low = sorted((_relative_luminance(foreground), _relative_luminance(background)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_primary_and_secondary_text_contrast_is_accessible() -> None:
    assert _contrast_ratio("#FFFFFF", "#7168D1") >= 4.5
    assert _contrast_ratio("#747188", "#FAFAFE") >= 4.5
    assert _contrast_ratio("#427D79", "#F7FCFB") >= 4.5


def test_selectable_menus_use_riluma_lavender_dropdown_and_popup_styles() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "src" / "riluma_desktop" / "main.py").read_text(encoding="utf-8")
    stylesheet = source.split('APP_STYLESHEET = """', 1)[1].split('"""', 1)[0]
    required_rules = (
        "QComboBox::drop-down",
        "QComboBox::down-arrow",
        "QComboBox QAbstractItemView::item:hover",
        "QComboBox QAbstractItemView::item:selected",
        "QMenu::item:selected",
        "border-radius: 8px",
        "background: #F6F4FF",
        "background: #EAE7FF",
    )
    for rule in required_rules:
        assert rule in stylesheet


def test_selectable_menu_styles_do_not_change_advanced_dialog_structure() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "src" / "riluma_desktop" / "main.py").read_text(encoding="utf-8")
    assert 'self.tabs.addTab(export_tab, "Exportación")' in source
    assert 'self.tabs.addTab(audio_tab, "Subtítulos y audio")' in source
    assert 'self.tabs.addTab(watermark_tab, "Marca de agua")' in source
    assert 'buttons.accepted.connect(self.accept)' in source
    assert 'buttons.rejected.connect(self.reject)' in source


def test_advanced_settings_dialog_buttons_are_explicitly_in_spanish() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "src" / "riluma_desktop" / "main.py").read_text(encoding="utf-8")
    assert 'save_button.setText("Guardar")' in source
    assert 'cancel_button.setText("Cancelar")' in source
    assert 'buttons.accepted.connect(self.accept)' in source
    assert 'buttons.rejected.connect(self.reject)' in source
    assert 'save_button.setAccessibleName("Guardar configuración")' in source
    assert 'cancel_button.setAccessibleName("Cancelar cambios")' in source


def test_advanced_subtitle_selector_exposes_all_render_engine_presets_and_preview() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "src" / "riluma_desktop" / "main.py").read_text(encoding="utf-8")
    assert 'self._combo(list(SUBTITLE_STYLE_PRESETS.keys())' in source
    assert 'self.subtitle_preview_label.setObjectName("subtitleStylePreview")' in source
    assert 'self.subtitle_style.currentTextChanged.connect(self._schedule_subtitle_style_preview)' in source
    assert 'class SubtitlePreviewWorker(QThread)' in source
    assert 'render_subtitle_preview(' in source
    assert '"Vista previa"' in source


def test_desktop_uses_platform_neutral_short_video_product_copy() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "src" / "riluma_desktop" / "main.py").read_text(encoding="utf-8")
    assert 'subtitle = QLabel("Generador inteligente de videos cortos para Instagram, Facebook y YouTube.")' in source
    assert '"Video vertical 9:16 · 1080 × 1920 · 30 FPS"' in source
    assert 'export_form.addRow("Guardar video en", self.output[0])' in source
    assert 'self.generate_button = QPushButton("Generar video")' in source
    for obsolete_label in (
        'Guardar Reel en', 'Guardar Reel', 'montará tu Reel',
        'Reel creado correctamente', 'Error al generar el Reel',
    ):
        assert obsolete_label not in source
