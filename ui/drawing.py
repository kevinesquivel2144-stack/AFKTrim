"""Small smooth images, made in memory, so the app ships no image files."""

from __future__ import annotations

import base64
import math
import struct
import tkinter as tk
import zlib
from collections.abc import Callable, Sequence

from core.pictures import picture_to_png
from core.system import shipped_files
from core.winapi import IS_WINDOWS
from ui.theme import ACCENT, CARD, GLOW

Coverage = Callable[[int, int], float]


def rounded_coverage(
    x: float, y: float, left: float, top: float, right: float, bottom: float,
    radius: float,
) -> float:
    """How much of pixel (x, y) lies inside a rounded rectangle, 0 to 1."""
    if not (left <= x < right and top <= y < bottom):
        return 0.0
    corner_x = x < left + radius or x >= right - radius
    corner_y = y < top + radius or y >= bottom - radius
    if not (corner_x and corner_y):
        return 1.0
    center_x = left + radius if x < left + radius else right - radius
    center_y = top + radius if y < top + radius else bottom - radius
    steps = (0.125, 0.375, 0.625, 0.875)
    inside = sum(
        (x + dx - center_x) ** 2 + (y + dy - center_y) ** 2 <= radius ** 2
        for dx in steps for dy in steps
    )
    return inside / 16


def polygon_coverage(
    points: list[tuple[float, float]], size: int,
) -> list[list[float]]:
    """The same for a polygon, worked out for a whole size x size image."""
    rows = [[0.0] * size for _ in range(size)]
    edges = list(zip(points, points[1:] + points[:1]))
    for line in range(size * 4):  # four scan lines per pixel row
        y = (line + 0.5) / 4
        crossings = sorted(
            x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            for (x1, y1), (x2, y2) in edges if (y1 <= y) != (y2 <= y)
        )
        for start, end in zip(crossings[::2], crossings[1::2]):
            for x in range(max(0, int(start)), min(size, int(end) + 1)):
                overlap = min(end, x + 1) - max(start, x)
                rows[line // 4][x] += max(overlap, 0) / 4
    return rows


def rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def png_image(
    master: tk.Misc, width: int, height: int, rows: bytes | bytearray,
) -> tk.PhotoImage:
    """An image from RGBA rows, each with one zero byte in front."""
    def chunk(kind: bytes, content: bytes) -> bytes:
        check = struct.pack(">I", zlib.crc32(kind + content))
        return struct.pack(">I", len(content)) + kind + content + check

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
           + chunk(b"IDAT", zlib.compress(bytes(rows), 1)) + chunk(b"IEND", b""))
    return tk.PhotoImage(master=master, data=base64.b64encode(png))


def make_image(
    master: tk.Misc, width: int, height: int,
    layers: Sequence[tuple[Coverage, str]],
) -> tk.PhotoImage:
    """Stack (coverage(x, y), color) layers on a transparent background."""
    colored = [(cover, rgb(color)) for cover, color in layers]
    data = bytearray()
    for y in range(height):
        data.append(0)
        for x in range(width):
            pixel, alpha = [0.0, 0.0, 0.0], 0.0
            for cover, color in colored:
                amount = cover(x, y)
                if amount > 0:
                    below = alpha * (1 - amount)
                    alpha = amount + below
                    pixel = [
                        (c * amount + p * below) / alpha
                        for c, p in zip(color, pixel)
                    ]
            data.extend(min(255, round(c)) for c in (*pixel, alpha * 255))
    return png_image(master, width, height, data)


def cloud_image(
    master: tk.Misc, width: int, height: int, color: str, strength: float,
) -> tk.PhotoImage:
    """A soft oval glow that fades to nothing at its edges."""
    def fade(size: int) -> list[float]:
        # A cosine reaches exactly zero at the edge, so no outline shows.
        return [math.sin(math.pi * (i + 0.5) / size) ** 2 for i in range(size)]

    pixels = [bytes((*rgb(color), alpha)) for alpha in range(256)]
    across, data = fade(width), bytearray()
    for down in fade(height):
        peak = 255 * strength * down
        data.append(0)
        data += b"".join([pixels[int(peak * x + 0.5)] for x in across])
    return png_image(master, width, height, data)


def bolt_icon(master: tk.Misc, size: int) -> tk.PhotoImage:
    """The app icon: a purple bolt on a charcoal square."""
    shape = ((0.60, 0.12), (0.25, 0.56), (0.46, 0.56),
             (0.39, 0.88), (0.75, 0.43), (0.54, 0.43))
    bolt = polygon_coverage([(x * size, y * size) for x, y in shape], size)
    edge, radius = max(1, size // 24), size * 0.22
    return make_image(master, size, size, [
        (lambda x, y: rounded_coverage(x, y, 0, 0, size, size, radius), ACCENT),
        (lambda x, y: rounded_coverage(
            x, y, edge, edge, size - edge, size - edge, radius - edge), CARD),
        (lambda x, y: bolt[y][x], GLOW),
    ])


def load_picture(
    master: tk.Misc, name: str, width: int, height: int,
) -> tk.PhotoImage | None:
    """A PhotoImage of a shipped PNG that fits the box, or None without one."""
    for path in shipped_files(name):
        if IS_WINDOWS:
            try:
                png = picture_to_png(path, width, height)
                return tk.PhotoImage(master=master, data=base64.b64encode(png))
            except (OSError, ValueError, tk.TclError):
                pass  # try it the plain way
        try:
            image = tk.PhotoImage(master=master, file=str(path))
        except tk.TclError:
            continue  # damaged, or not a PNG
        factor = max(-(-image.width() // width), -(-image.height() // height), 1)
        return image.subsample(factor) if factor > 1 else image
    return None


class RoundBox:
    """A rounded rectangle with a thin border, drawn on a canvas.

    Lines and fills are plain canvas items. Only the four corners are images,
    because a Tk canvas on Windows draws curves with rough edges. The images
    are made once for each color and shared by every box.
    """

    _corners: dict[tuple[object, ...], tuple[tk.PhotoImage, ...]] = {}
    _coverage: dict[int, list[tuple[int, int, float, float]]] = {}

    def __init__(self, canvas: tk.Canvas, radius: int, outside: str) -> None:
        self.canvas, self.radius, self.outside = canvas, radius, outside
        self.body = canvas.create_rectangle(0, 0, 0, 0, width=0)
        self.edges = [canvas.create_line(0, 0, 0, 0) for _ in range(4)]
        self.corners = [
            canvas.create_image(0, 0, anchor="nw") for _ in range(4)]
        self.colors = ("", "")

    @classmethod
    def forget_images(cls) -> None:
        """Images belong to one window, so a new window needs new ones."""
        cls._corners.clear()

    def resize(self, width: int, height: int) -> None:
        right, bottom, r = width - 1, height - 1, self.radius
        move = self.canvas.coords
        move(self.body, 0, 0, width, height)
        for edge, points in zip(self.edges, (
            (0, 0, width, 0), (0, bottom, width, bottom),
            (0, 0, 0, height), (right, 0, right, height),
        )):
            move(edge, *points)
        for corner, (x, y) in zip(self.corners, (
            (0, 0), (width - r, 0), (0, height - r), (width - r, height - r),
        )):
            move(corner, x, y)

    def paint(self, fill: str, border: str) -> None:
        if self.colors == (fill, border):
            return
        self.colors = (fill, border)
        change = self.canvas.itemconfig
        change(self.body, fill=fill)
        for edge in self.edges:
            change(edge, fill=border)
        for corner, image in zip(self.corners, self._images(fill, border)):
            change(corner, image=image)

    def _images(self, fill: str, border: str) -> tuple[tk.PhotoImage, ...]:
        key = (self.radius, self.outside, fill, border)
        images = self._corners.get(key)
        if images is None:
            images = self._corners[key] = tuple(
                self._draw(fill, border, right, bottom)
                for bottom in (False, True) for right in (False, True))
        return images

    def _draw(self, fill: str, border: str, right: bool, bottom: bool) -> tk.PhotoImage:
        r = self.radius
        if r not in self._coverage:
            size = 4 * r
            self._coverage[r] = [
                (x, y, rounded_coverage(x, y, 0, 0, size, size, r),
                 rounded_coverage(x, y, 1, 1, size - 1, size - 1, r - 1))
                for y in range(r) for x in range(r)]
        outside, line, inside = rgb(self.outside), rgb(border), rgb(fill)
        pixels = {}
        for x, y, outer, inner in self._coverage[r]:
            pixels[r - 1 - x if right else x, r - 1 - y if bottom else y] = bytes(
                round(o * (1 - outer) + b * (outer - inner) + f * inner)
                for o, b, f in zip(outside, line, inside)) + b"\xff"
        rows = b"".join(
            b"\0" + b"".join(pixels[x, y] for x in range(r)) for y in range(r))
        return png_image(self.canvas, r, r, rows)
