#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generación de subtítulos ASS/SRT y estilos de renderizado."""
import html
import re
import unicodedata
from pathlib import Path

from reel_constants import WIDTH, HEIGHT
from subtitle_timing import _parse_srt_timestamp, format_ass_timestamp, validate_srt_text

SUBTITLE_STYLE_PRESETS = {
    # Valores de color ASS: &HAABBGGRR. Mantener Arial como fallback compatible.
    "Karaoke": {"primary": "&H0000D7FF", "secondary": "&H00FFFFFF", "outline_colour": "&H00101010", "back": "&H80000000", "bold": -1, "italic": 0, "border": 1, "outline": 4.0, "shadow": 1.0, "size": 62.0, "karaoke": True, "srt_karaoke": True},
    # ASS aplica PrimaryColour a las sílabas ya resaltadas y SecondaryColour a las que aún no llegan.
    # NeoVerde mantiene el texto pendiente blanco y resalta en verde (#55F51D) durante la reproducción,
    # tanto con marcas de palabra de Whisper como al convertir una transcripción editada desde SRT.
    "NeoVerde": {"primary": "&H001DF555", "secondary": "&H00FFFFFF", "outline_colour": "&H00101010", "back": "&H80000000", "bold": -1, "italic": 0, "border": 1, "outline": 4.0, "shadow": 1.0, "size": 62.0, "karaoke": True, "srt_karaoke": True},
    "Clásico": {"primary": "&H00FFFFFF", "secondary": "&H00FFFFFF", "outline_colour": "&H00000000", "back": "&H80000000", "bold": -1, "italic": 0, "border": 1, "outline": 3.2, "shadow": 1.2, "size": 59.0, "karaoke": False},
    "Minimalista": {"primary": "&H00FFFFFF", "secondary": "&H00FFFFFF", "outline_colour": "&H70000000", "back": "&H00000000", "bold": 0, "italic": 0, "border": 1, "outline": 1.2, "shadow": 0.0, "size": 52.0, "karaoke": False},
    "Caja sólida": {"primary": "&H00FFFFFF", "secondary": "&H00FFFFFF", "outline_colour": "&H90000000", "back": "&H90000000", "bold": -1, "italic": 0, "border": 3, "outline": 9.0, "shadow": 0.0, "size": 54.0, "karaoke": False},
    "Neón": {"primary": "&H00FFFF00", "secondary": "&H00FF66FF", "outline_colour": "&H004A0A5C", "back": "&H70000000", "bold": -1, "italic": 0, "border": 1, "outline": 4.8, "shadow": 2.0, "size": 58.0, "karaoke": False},
    "Impacto": {"primary": "&H0000E8FF", "secondary": "&H000080FF", "outline_colour": "&H00000000", "back": "&H90000000", "bold": -1, "italic": 0, "border": 1, "outline": 6.0, "shadow": 2.4, "size": 67.0, "karaoke": False},
    "Pastel": {"primary": "&H00F0D5FF", "secondary": "&H00FFFFFF", "outline_colour": "&H0060365D", "back": "&H700C082D", "bold": -1, "italic": 0, "border": 1, "outline": 3.0, "shadow": 1.0, "size": 58.0, "karaoke": False},
    # Presets orientados a Reels: alto contraste, ritmo visual y frases cortas.
    "Viral Pop": {"primary": "&H00FFFFFF", "secondary": "&H0000D7FF", "outline_colour": "&H00000000", "back": "&H70000000", "bold": -1, "italic": 0, "border": 1, "outline": 5.2, "shadow": 1.8, "size": 69.0, "karaoke": True, "srt_karaoke": True, "uppercase": True, "max_words": 4},
    "Palabra clave": {"primary": "&H00FFFFFF", "secondary": "&H00FFFFFF", "outline_colour": "&H00101010", "back": "&H80000000", "bold": -1, "italic": 0, "border": 1, "outline": 4.0, "shadow": 1.4, "size": 61.0, "karaoke": False, "highlight_keywords": True, "keyword_color": "&H0000D7FF"},
    "Punchline": {"primary": "&H00FFFFFF", "secondary": "&H00FFFFFF", "outline_colour": "&H00000000", "back": "&H80000000", "bold": -1, "italic": 0, "border": 1, "outline": 5.8, "shadow": 2.0, "size": 70.0, "karaoke": False, "uppercase": True, "highlight_keywords": True, "keyword_color": "&H003F50FF", "max_words": 4},
    "Reacción": {"primary": "&H00FFFFFF", "secondary": "&H00FFFF00", "outline_colour": "&H00101010", "back": "&H80000000", "bold": -1, "italic": 0, "border": 1, "outline": 4.5, "shadow": 1.8, "size": 65.0, "karaoke": True, "srt_karaoke": True, "max_words": 4},
}

_SUBTITLE_STOPWORDS = set("a al algo ante bajo cabe con contra cual cuales cuando como cómo de del desde donde durante e el ella ellas ellos en entre era eramos es esa esas ese eso esos esta estaba estaban estado estas este esto estos fue fueron ha habia había han hasta hay la las le les lo los mas más me mi mis mucha muchas mucho muchos muy nada ni no nos nuestra nuestras nuestro nuestros o otra otras otro otros para pero por porque que qué quien se sea ser si sin sobre son su sus te tiene todo todos tu tus un una unas uno unos y ya the a an and are as at be been being by for from has have he her hers him his i if in into is it its me my of on or our ours she that the their theirs them then there these they this those to was we were what when where which who will with you your yours".split())

_SUBTITLE_ATTENTION_WORDS = set("error secreto secreto misterio imposible peligro nunca siempre descubre descubre grave real verdad increíble increible cambia detente espera falso falso oculto extraño extrano impactante jamás jamas alerta atención atencion cuidado prueba razón razon riesgo falla bug hidden secret mystery impossible danger never always discover truth real unbelievable changes wait stop wrong exposed shocking warning careful proof reason risk".split())

def _ass_escape(text):
    # Evita que texto reconocido se convierta accidentalmente en instrucciones ASS.
    value = str(text).replace("\r", " ").replace("\n", " ")
    value = value.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
    return value.strip()

def _is_attention_word(word):
    """Heurística simple y local para resaltar sustantivos/adjetivos relevantes en subtítulos."""
    normalized = unicodedata.normalize("NFKD", str(word or "").lower())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    token = re.sub(r"[^a-z0-9]", "", normalized)
    if len(token) < 4 or token in _SUBTITLE_STOPWORDS:
        return False
    return token in _SUBTITLE_ATTENTION_WORDS or len(token) >= 7

def _format_subtitle_word(word, style="Karaoke"):
    """Aplica capitalización y resaltado por palabra a los estilos de retención."""
    preset = SUBTITLE_STYLE_PRESETS.get(str(style), SUBTITLE_STYLE_PRESETS["Karaoke"])
    value = str(word)
    if preset.get("uppercase"):
        value = value.upper()
    if preset.get("highlight_keywords") and _is_attention_word(word):
        color = preset.get("keyword_color", "&H0000D7FF")
        return r"{\c" + color + r"&\b1}" + value + r"{\rDynamic}"
    return value

def _format_subtitle_caption(text, style="Karaoke", duration=None):
    """Aplica estilos por palabra a SRT, manteniendo el tiempo del cue."""
    preset = SUBTITLE_STYLE_PRESETS.get(str(style), SUBTITLE_STYLE_PRESETS["Karaoke"])
    chunks = re.split(r"(\\N|\s+)", str(text))
    word_indices = [i for i, chunk in enumerate(chunks) if chunk and not chunk.isspace() and chunk != r"\N"]
    # Mantiene compatibilidad con SRT clásicos: el karaoke por cue se activa solo en presets de retención.
    karaoke = bool(preset.get("srt_karaoke") and duration is not None)
    total_cs = max(len(word_indices), int(round(max(0.0, float(duration or 0.0)) * 100))) if karaoke else 0
    weights = [max(1, len(chunks[i])) for i in word_indices]
    total_weight = sum(weights) or 1
    assigned = 0
    centiseconds_by_index = {}
    if karaoke:
        for position, index in enumerate(word_indices):
            if position == len(word_indices) - 1:
                cents = max(1, total_cs - assigned)
            else:
                cents = max(1, int(round(total_cs * weights[position] / total_weight)))
                assigned += cents
            centiseconds_by_index[index] = cents
    rendered = []
    for index, chunk in enumerate(chunks):
        if not chunk:
            continue
        if chunk == r"\N" or chunk.isspace():
            rendered.append(chunk)
            continue
        if index in centiseconds_by_index:
            rendered.append(r"{\k" + str(centiseconds_by_index[index]) + "}")
        rendered.append(_format_subtitle_word(chunk, style))
    return "".join(rendered)

def _subtitle_header(width=WIDTH, height=HEIGHT, font_scale=1.0, position="Abajo", style="Karaoke"):
    """Crea cabecera ASS para el estilo elegido sin cambiar los tiempos del subtítulo."""
    base_scale = max(0.45, min(1.25, int(height) / 1920.0))
    font_scale = max(0.55, min(1.5, float(font_scale)))
    scale = base_scale * font_scale
    preset = SUBTITLE_STYLE_PRESETS.get(str(style), SUBTITLE_STYLE_PRESETS["Karaoke"])
    font_size = max(22, min(88, round(preset["size"] * scale)))
    outline = max(0, round(preset["outline"] * scale))
    shadow = max(0, round(preset["shadow"] * scale))
    margin_x = max(28, round(70 * int(width) / 1080.0))
    alignment = {"Arriba": 8, "Centro": 5, "Abajo": 2}.get(str(position), 2)
    margin_y = max(32, round((90 if position == "Arriba" else 310 if position == "Abajo" else 0) * scale))
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Dynamic,Arial,{font_size},{preset['primary']},{preset['secondary']},{preset['outline_colour']},{preset['back']},{preset['bold']},{preset['italic']},0,0,100,100,0,0,{preset['border']},{outline},{shadow},{alignment},{margin_x},{margin_x},{margin_y},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

def create_ass(words, output, width=WIDTH, height=HEIGHT, font_scale=1.0, position="Abajo", style="Karaoke"):
    """Crea subtítulos legibles con karaoke sincronizado a marcas temporales reales."""
    max_chars = max(28, round(45 * int(width) / 1080.0))
    header = _subtitle_header(width, height, font_scale, position, style)
    karaoke_enabled = SUBTITLE_STYLE_PRESETS.get(str(style), SUBTITLE_STYLE_PRESETS["Karaoke"])["karaoke"]

    cleaned = []
    def safe_start(item):
        try:
            return float(item.get("start", 0))
        except (AttributeError, TypeError, ValueError):
            return float("inf")

    for item in sorted(words, key=safe_start):
        word = _ass_escape(item.get("word", ""))
        if not word:
            continue
        try:
            start = max(0.0, float(item["start"]))
            end = max(start + 0.02, float(item["end"]))
        except (KeyError, TypeError, ValueError):
            continue
        cleaned.append({"start": start, "end": end, "word": word})
    if not cleaned:
        raise RuntimeError("No hay palabras con marcas temporales válidas para crear subtítulos.")

    # Se separan las frases en pausas largas, por longitud y por número de palabras.
    chunks, current = [], []
    current_chars = 0
    style_preset = SUBTITLE_STYLE_PRESETS.get(str(style), SUBTITLE_STYLE_PRESETS["Karaoke"])
    max_words, pause_split = int(style_preset.get("max_words", 6)), 0.72
    for word in cleaned:
        gap = word["start"] - current[-1]["end"] if current else 0.0
        candidate_chars = current_chars + (1 if current else 0) + len(word["word"])
        if current and (len(current) >= max_words or candidate_chars > max_chars or gap > pause_split):
            chunks.append(current)
            current, current_chars = [], 0
        current_chars += (1 if current else 0) + len(word["word"])
        current.append(word)
    if current:
        chunks.append(current)

    lines = [header]
    for chunk in chunks:
        begin = chunk[0]["start"]
        end = max(chunk[-1]["end"], begin + 0.05)
        # ASS karaoke usa centésimas. El tiempo hasta la siguiente palabra incluye
        # la pausa breve que haya entre ellas, conservando la sincronización real.
        rendered = []
        line_chars = 0
        line_words = 0
        for index, word in enumerate(chunk):
            if index + 1 < len(chunk):
                span = max(0.01, chunk[index + 1]["start"] - word["start"])
            else:
                span = max(0.02, word["end"] - word["start"])
            centiseconds = max(1, min(6000, int(round(span * 100))))
            raw_visible = word["word"]
            visible = raw_visible.upper() if style_preset.get("uppercase") else raw_visible
            proposed = line_chars + (1 if line_words else 0) + len(raw_visible)
            # Salto explícito de línea: evita que frases largas se salgan del lienzo.
            if line_words and proposed > max(16, round(25 * int(width) / 1080.0)):
                rendered.append(r"\N")
                line_chars, line_words = 0, 0
            elif line_words:
                rendered.append(" ")
                line_chars += 1
            rendered.append((r"{\k" + str(centiseconds) + "}") if karaoke_enabled else "")
            rendered.append(_format_subtitle_word(raw_visible, style))
            line_chars += len(raw_visible)
            line_words += 1
        # Evita eventos con una duración nula por redondeo.
        event_end = max(end, begin + 0.06)
        lines.append(f"Dialogue: 0,{format_ass_timestamp(begin)},{format_ass_timestamp(event_end)},Dynamic,,0,0,0,,{''.join(rendered)}")
    Path(output).write_text("\n".join(lines) + "\n", encoding="utf-8-sig")

def create_ass_from_srt(srt_path, duration, output, width=WIDTH, height=HEIGHT, font_scale=1.0, position="Abajo", style="Karaoke"):
    """Convierte SRT en ASS conservando los tiempos de cada frase."""
    source = Path(str(srt_path or "")).expanduser()
    if not source.is_file() or source.suffix.lower() != ".srt":
        raise RuntimeError("Selecciona un archivo de subtítulos SRT existente.")
    try:
        text = source.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = source.read_text(encoding="cp1252")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    validate_srt_text(text)
    blocks = re.split(r"\n\s*\n", text.strip())
    duration = max(0.1, float(duration))
    lines = [_subtitle_header(width, height, font_scale, position, style)]


    cues = []
    for block_number, block in enumerate(blocks, start=1):
        rows = [row.strip() for row in block.split("\n") if row.strip()]
        timing_index = next((idx for idx, row in enumerate(rows) if "-->" in row), -1)
        if timing_index < 0:
            continue
        start_text, end_text = [part.strip().split()[0] for part in rows[timing_index].split("-->", 1)]
        try:
            start = _parse_srt_timestamp(start_text)
            end = _parse_srt_timestamp(end_text)
        except ValueError as exc:
            raise RuntimeError(f"SRT con tiempo inválido en el bloque {block_number}: {exc}") from exc
        start = max(0.0, min(duration, start))
        end = max(0.0, min(duration, end))
        if end - start < 0.03:
            continue
        cue_text = rows[timing_index + 1:]
        if not cue_text:
            continue
        cleaned_rows = []
        for row in cue_text:
            row = html.unescape(re.sub(r"<[^>]*>", "", row))
            cleaned_rows.append(_ass_escape(row))
        rendered = r"\N".join(cleaned_rows).strip()
        if rendered:
            rendered = _format_subtitle_caption(rendered, style, max(0.03, end - start))
            cues.append((start, end, rendered))
    if not cues:
        raise RuntimeError("No se encontraron subtítulos SRT válidos dentro de la duración de la narración.")
    cues.sort(key=lambda cue: (cue[0], cue[1]))
    for start, end, cue_text in cues:
        lines.append(f"Dialogue: 0,{format_ass_timestamp(start)},{format_ass_timestamp(end)},Dynamic,,0,0,0,,{cue_text}")
    Path(output).write_text("\n".join(lines) + "\n", encoding="utf-8-sig")

def create_ass_from_manual_lines(text, duration, output, width=WIDTH, height=HEIGHT, font_scale=1.0, position="Abajo", style="Karaoke"):
    """Renderiza texto corregido por el usuario, una frase por línea.

    Como el texto manual no trae marcas de tiempo, las frases se distribuyen por
    duración según su longitud. Para sincronización exacta, usar el modo Whisper.
    """
    phrases = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    if not phrases:
        raise RuntimeError("Escribe al menos una frase en el editor de subtítulos manuales.")
    duration = max(0.1, float(duration))
    weights = [max(1, len(phrase)) for phrase in phrases]
    total_weight = sum(weights)
    lines = [_subtitle_header(width, height, font_scale, position, style)]
    karaoke_enabled = SUBTITLE_STYLE_PRESETS.get(str(style), SUBTITLE_STYLE_PRESETS["Karaoke"])["karaoke"]


    cursor = 0.0
    for index, (phrase, weight) in enumerate(zip(phrases, weights)):
        phrase_duration = duration - cursor if index == len(phrases) - 1 else duration * weight / total_weight
        phrase_duration = max(0.04, phrase_duration)
        begin = cursor
        end = min(duration, cursor + phrase_duration)
        words = [_ass_escape(word) for word in phrase.split() if word.strip()]
        word_weights = [max(1, len(word)) for word in words]
        remaining_cs = max(len(words), int(round((end - begin) * 100)))
        total_word_weight = max(1, sum(word_weights))
        rendered = []
        assigned = 0
        for word_index, (word, word_weight) in enumerate(zip(words, word_weights)):
            if word_index:
                rendered.append(" ")
            if word_index == len(words) - 1:
                cents = max(1, remaining_cs - assigned)
            else:
                cents = max(1, int(round(remaining_cs * word_weight / total_word_weight)))
                assigned += cents
            rendered.append((r"{\k" + str(cents) + "}") if karaoke_enabled else "")
            rendered.append(_format_subtitle_word(word, style))
        lines.append(f"Dialogue: 0,{format_ass_timestamp(begin)},{format_ass_timestamp(max(begin + 0.04, end))},Dynamic,,0,0,0,,{''.join(rendered)}")
        cursor = end
    Path(output).write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
