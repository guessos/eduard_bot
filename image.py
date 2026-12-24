"""Сборка демотиватора: фото в белой рамке на чёрном фоне и две строки текста."""

from __future__ import annotations

import io
import os
import random

from PIL import Image, ImageDraw, ImageFont

FONT_PATH = os.getenv("DEMOTIVATOR_FONT", "C:/Windows/Fonts/times.ttf")  # взято из бота-образца

CANVAS_W = 1200
CANVAS_H = 1100

BORDER_OUTER = 80  # отступ рамки от краёв холста
BORDER_LINE = 3  # толщина белой рамки
BORDER_INNER = 2  # зазор между рамкой и фото

PHOTO_W = 1014  # фото всегда растягивается до 4:3, без обрезки
PHOTO_H = 760

LINE1_SIZE = 80  # заголовок
LINE2_SIZE = 42  # подпись
GAP_LINES = 18

TEXT_TOP_MARGIN = 70  # расстояние от рамки до текстовой зоны
PADDING_FROM_BOTTOM = 60

# Иногда убираем строку, чтобы демотиваторы не выглядели одинаково.
DROP_LINE1_CHANCE = 0.05
DROP_LINE2_CHANCE = 0.15


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    """Шрифт из FONT_PATH, а если его нет (Linux, CI) — встроенный шрифт Pillow."""
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except OSError:
        return ImageFont.load_default(size)


def _normalize(text: str) -> str:
    """Склеивает строки в одну и переводит в нижний регистр."""
    return " ".join(text.splitlines()).strip().lower()


def _text_height(text: str, font: ImageFont.FreeTypeFont) -> int:
    """Высота текста в пикселях без сжатия; 0 для пустой строки."""
    if not text:
        return 0
    draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    _, top, _, bottom = draw.textbbox((0, 0), text, font=font)
    return bottom - top


def _draw_single_line_forced(
    canvas: Image.Image,
    text: str,
    font: ImageFont.FreeTypeFont,
    y_center: int,
    max_width: int,
    color: str = "white",
) -> int:
    """Рисует текст в одну строку по центру холста.

    Если текст не помещается в max_width, он сжимается по горизонтали,
    а не переносится. Вокруг текста оставлен запас по высоте, чтобы не
    обрезались хвосты букв «у», «д», «р». Возвращает Y для следующей строки.
    """
    if not text.strip():
        return y_center

    probe = ImageDraw.Draw(canvas)
    x0, y0, x1, y1 = probe.textbbox((0, 0), text, font=font)
    text_w = x1 - x0
    text_h = y1 - y0
    v_pad = int(font.size * 0.4)
    h_pad = 20

    layer_w = max(text_w + h_pad * 2, 1)
    layer_h = max(text_h + v_pad * 2, 1)
    layer = Image.new("RGBA", (layer_w, layer_h), (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((layer_w // 2, layer_h // 2), text, fill=color, font=font, anchor="mm")

    if text_w > max_width:
        new_w = max_width
        layer = layer.resize((new_w, layer_h), Image.Resampling.LANCZOS)
    else:
        new_w = text_w

    canvas.paste(layer, ((canvas.width - new_w) // 2, y_center - layer_h // 2), layer)
    return y_center + font.size


def make_demotivator(img: Image.Image, line1: str, line2: str) -> bytes:
    """Возвращает PNG демотиватора размером CANVAS_W x CANVAS_H.

    line1 — крупный заголовок, line2 — подпись под ним. Если заголовок
    пустой, а подпись есть, подпись поднимается на место заголовка.
    """
    img = img.convert("RGB")
    line1 = _normalize(line1)
    line2 = _normalize(line2)

    if random.random() < DROP_LINE1_CHANCE:
        line1 = ""
    if random.random() < DROP_LINE2_CHANCE:
        line2 = ""
    if not line1 and line2:
        line1, line2 = line2, ""

    font1 = _load_font(LINE1_SIZE)
    font2 = _load_font(LINE2_SIZE)

    photo = img.resize((PHOTO_W, PHOTO_H), resample=Image.Resampling.LANCZOS)
    frame_w = PHOTO_W + (BORDER_LINE + BORDER_INNER) * 2
    frame_h = PHOTO_H + (BORDER_LINE + BORDER_INNER) * 2
    max_text_w = CANVAS_W - BORDER_OUTER * 2

    # Центрируем текстовый блок по вертикали в зоне под рамкой.
    h1 = _text_height(line1, font1)
    h2 = _text_height(line2, font2)
    text_block_h = h1 + (GAP_LINES + h2 if h2 else 0)
    text_zone_top = BORDER_OUTER + frame_h + TEXT_TOP_MARGIN
    text_zone_bottom = CANVAS_H - PADDING_FROM_BOTTOM
    y_text = text_zone_top + (text_zone_bottom - text_zone_top - text_block_h) // 2

    canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), (0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle(
        [BORDER_OUTER, BORDER_OUTER, BORDER_OUTER + frame_w, BORDER_OUTER + frame_h],
        outline="white",
        width=BORDER_LINE,
    )
    offset = BORDER_OUTER + BORDER_LINE + BORDER_INNER
    canvas.paste(photo, (offset, offset))

    y_after_title = _draw_single_line_forced(canvas, line1, font1, y_text, max_text_w)
    if line2:
        _draw_single_line_forced(canvas, line2, font2, y_after_title + GAP_LINES, max_text_w)

    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
    return buf.getvalue()
