"""Pictures, through GDI+, which is part of Windows.

Tk cannot show JPEG files and can only shrink a picture by leaving out pixels,
which makes small text unreadable. The screenshot is only ever taken when the
Master Hub of the same PC asks for one.
"""

from __future__ import annotations

import ctypes
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path
from typing import Any

from core import APP_ID
from core.winapi import IS_WINDOWS, _declare, user32

JPEG_START = b"\xff\xd8\xff"
# {557CF4xx-1A04-11D3-9A73-0000F81EF32E}, as the bytes of a GUID in memory
PNG_ENCODER = bytes.fromhex("06f47c55041ad3119a730000f81ef32e")
JPEG_ENCODER = bytes.fromhex("01f47c55041ad3119a730000f81ef32e")
# {1D5BE4B5-FA4A-452D-9CDD-5DB35105E7EB}
JPEG_QUALITY = bytes.fromhex("b5e45b1d4afa2d459cdd5db35105e7eb")
SCREENSHOT_WIDTH = 640


class GdiplusStartupInput(ctypes.Structure):
    _fields_ = [
        ("GdiplusVersion", ctypes.c_uint32),
        ("DebugEventCallback", ctypes.c_void_p),
        ("SuppressBackgroundThread", wintypes.BOOL),
        ("SuppressExternalCodecs", wintypes.BOOL),
    ]


class EncoderParameter(ctypes.Structure):
    _fields_ = [
        ("Guid", ctypes.c_ubyte * 16),
        ("NumberOfValues", ctypes.c_uint32),
        ("Type", ctypes.c_uint32),
        ("Value", ctypes.c_void_p),
    ]


class EncoderParameters(ctypes.Structure):
    """GDI+'s EncoderParameters with room for one parameter."""
    _fields_ = [("Count", ctypes.c_uint32), ("Parameter", EncoderParameter)]


@contextmanager
def _gdiplus() -> Iterator[Any]:
    """Load GDI+ for the length of a with block."""
    dll = ctypes.WinDLL("gdiplus")
    status, pointer, number = ctypes.c_int, ctypes.c_void_p, ctypes.c_int
    for name, *arguments in (
        ("GdiplusStartup", ctypes.POINTER(ctypes.c_size_t),
         ctypes.POINTER(GdiplusStartupInput), pointer),
        ("GdipLoadImageFromFile", wintypes.LPCWSTR, ctypes.POINTER(pointer)),
        ("GdipCreateBitmapFromHBITMAP", pointer, pointer, ctypes.POINTER(pointer)),
        ("GdipGetImageWidth", pointer, ctypes.POINTER(ctypes.c_uint)),
        ("GdipGetImageHeight", pointer, ctypes.POINTER(ctypes.c_uint)),
        ("GdipCreateBitmapFromScan0", number, number, number, number, pointer,
         ctypes.POINTER(pointer)),
        ("GdipGetImageGraphicsContext", pointer, ctypes.POINTER(pointer)),
        ("GdipSetInterpolationMode", pointer, number),
        ("GdipSetPixelOffsetMode", pointer, number),
        ("GdipDrawImageRectI", pointer, pointer, number, number, number, number),
        ("GdipDeleteGraphics", pointer),
        ("GdipSaveImageToFile", pointer, wintypes.LPCWSTR, pointer, pointer),
        ("GdipDisposeImage", pointer),
    ):
        _declare(dll, name, status, *arguments)
    _declare(dll, "GdiplusShutdown", None, ctypes.c_size_t)
    token = ctypes.c_size_t()
    _check_gdi(dll.GdiplusStartup(
        ctypes.byref(token), ctypes.byref(GdiplusStartupInput(1)), None))
    try:
        yield dll
    finally:
        dll.GdiplusShutdown(token)


def _check_gdi(code: int) -> None:
    if code:
        raise OSError(f"picture error {code}")


def _save_scaled(
    dll: Any, image: Any, width: int, height: int, encoder: bytes,
    options: EncoderParameters | None, largest: int,
) -> bytes:
    """Shrink a GDI+ image smoothly to fit the box, and return it as a file."""
    pointer = ctypes.c_void_p
    small, canvas = pointer(), pointer()
    wide, high = ctypes.c_uint(), ctypes.c_uint()
    try:
        _check_gdi(dll.GdipGetImageWidth(image, ctypes.byref(wide)))
        _check_gdi(dll.GdipGetImageHeight(image, ctypes.byref(high)))
        if max(wide.value, high.value) > largest:
            raise ValueError("the picture is too large")
        scale = min(width / wide.value, height / high.value)
        if scale < 1:
            size = [max(1, round(side.value * scale)) for side in (wide, high)]
            _check_gdi(dll.GdipCreateBitmapFromScan0(
                *size, 0, 0x26200A, None, ctypes.byref(small)))  # 32-bit ARGB
            _check_gdi(dll.GdipGetImageGraphicsContext(small, ctypes.byref(canvas)))
            _check_gdi(dll.GdipSetInterpolationMode(canvas, 7))  # smooth bicubic
            _check_gdi(dll.GdipSetPixelOffsetMode(canvas, 2))    # high quality
            _check_gdi(dll.GdipDrawImageRectI(canvas, image, 0, 0, *size))
        with tempfile.TemporaryDirectory(prefix=APP_ID) as folder:
            target = Path(folder, "out.tmp")
            _check_gdi(dll.GdipSaveImageToFile(
                small or image, str(target), ctypes.create_string_buffer(encoder, 16),
                None if options is None else ctypes.byref(options)))
            return target.read_bytes()
    finally:
        if canvas:
            dll.GdipDeleteGraphics(canvas)
        if small:
            dll.GdipDisposeImage(small)


def picture_to_png(source: Path, width: int, height: int, largest: int = 8_000) -> bytes:
    """Read a picture and return it as PNG, shrunk smoothly to fit if needed."""
    with _gdiplus() as dll:
        image = ctypes.c_void_p()
        _check_gdi(dll.GdipLoadImageFromFile(str(source), ctypes.byref(image)))
        try:
            return _save_scaled(
                dll, image, width, height, PNG_ENCODER, None, largest)
        finally:
            dll.GdipDisposeImage(image)


def jpeg_to_png(jpeg: bytes) -> bytes:
    """Convert a received screenshot, because Tk cannot show JPEG files."""
    if not jpeg.startswith(JPEG_START):
        raise ValueError("not a JPEG picture")
    limit = 2 * SCREENSHOT_WIDTH
    with tempfile.TemporaryDirectory(prefix=APP_ID) as folder:
        source = Path(folder, "in.jpg")
        source.write_bytes(jpeg)
        return picture_to_png(source, limit, limit, largest=limit)


def take_screenshot(quality: int = 60) -> bytes:
    """This session's main screen as a small JPEG.

    Raises OSError while the session is locked, minimized or disconnected,
    because Windows does not draw its screen then.
    """
    if not IS_WINDOWS:
        raise OSError("Windows only")
    gdi32 = ctypes.WinDLL("gdi32")
    handle, number = wintypes.HANDLE, ctypes.c_int
    _declare(user32, "GetDC", handle, wintypes.HWND)
    _declare(user32, "ReleaseDC", number, wintypes.HWND, handle)
    _declare(gdi32, "CreateCompatibleDC", handle, handle)
    _declare(gdi32, "CreateCompatibleBitmap", handle, handle, number, number)
    _declare(gdi32, "SelectObject", handle, handle, handle)
    _declare(gdi32, "BitBlt", wintypes.BOOL, handle, number, number, number, number,
             handle, number, number, wintypes.DWORD)
    _declare(gdi32, "DeleteObject", wintypes.BOOL, handle)
    _declare(gdi32, "DeleteDC", wintypes.BOOL, handle)

    width, height = (user32.GetSystemMetrics(index) for index in (0, 1))
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen) if screen else None
    bitmap = gdi32.CreateCompatibleBitmap(screen, width, height) if memory else None
    try:
        copied = False
        if bitmap:
            before = gdi32.SelectObject(memory, bitmap)
            # SRCCOPY | CAPTUREBLT, so see-through windows are included
            copied = bool(gdi32.BitBlt(
                memory, 0, 0, width, height, screen, 0, 0, 0x00CC0020 | 0x40000000))
            gdi32.SelectObject(memory, before)
        if not copied:
            raise OSError("the session may be locked, minimized or disconnected")
        level = ctypes.c_uint32(quality)
        options = EncoderParameters(1, EncoderParameter(
            (ctypes.c_ubyte * 16)(*JPEG_QUALITY), 1, 4,  # 4: a 32-bit number
            ctypes.cast(ctypes.pointer(level), ctypes.c_void_p)))
        with _gdiplus() as dll:
            image = ctypes.c_void_p()
            _check_gdi(dll.GdipCreateBitmapFromHBITMAP(
                bitmap, None, ctypes.byref(image)))
            try:
                return _save_scaled(
                    dll, image, SCREENSHOT_WIDTH, 8_000, JPEG_ENCODER, options, 32_000)
            finally:
                dll.GdipDisposeImage(image)
    finally:
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if memory:
            gdi32.DeleteDC(memory)
        if screen:
            user32.ReleaseDC(None, screen)
