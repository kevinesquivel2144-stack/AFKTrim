"""Colors, fonts and spacing. Change the look of the whole app here."""

from __future__ import annotations

# --------------------------------------------------------------------------
# Colors
# --------------------------------------------------------------------------
BG = "#0B0B0D"            # window body and the active tab
CARD = "#141418"          # cards, tab strip, bottom bar
BORDER = "#1F1F26"
BUTTON = "#1B1B21"
TEXT = "#EDEDF0"
TEXT_DIM = "#9A9AA6"
ACCENT = "#6D5BD0"        # galaxy purple: anything switched on
ACCENT_HOVER = "#7E6DE0"
GLOW = "#9685F5"          # the brightest purple: the bolt, bars and stars
SWITCH_OFF = "#34343F"
GREEN = "#3FB950"
AMBER = "#D9A441"

NEBULA = ("#6D5BD0", "#3E5BC4", "#8A4FBF")       # soft clouds behind the cards
STARS = ("#EDEDF0", "#C9C2FF", "#A9C1FF")

# --------------------------------------------------------------------------
# Type
# --------------------------------------------------------------------------
FONT = ("Segoe UI", 9)
FONT_BOLD = ("Segoe UI", 10, "bold")
FONT_TITLE = ("Segoe UI Semibold", 15)
FONT_VALUE = ("Segoe UI", 12)
FONT_BIG = ("Segoe UI Semibold", 17)
FONT_CODE = ("Consolas", 9)

# --------------------------------------------------------------------------
# Spacing, in pixels at 100% display scaling
# --------------------------------------------------------------------------
MARGIN = 16    # page edge
GAP = 8        # between cards
PAD_X = 14     # inside a card
PAD_Y = 10
CARD_RADIUS = 10
BUTTON_RADIUS = 7

_scale = 1.0


def set_scale(scale: float) -> None:
    """Set once, from the display's DPI, before any widget is made."""
    global _scale
    _scale = max(1.0, scale)


def px(size: float) -> int:
    """Convert a size at 100% display scaling to real pixels."""
    return round(size * _scale)


def blend(back: str, front: str, amount: float) -> str:
    """Mix two #rrggbb colors. 0 gives back, 1 gives front."""
    pairs = ((int(back[i:i + 2], 16), int(front[i:i + 2], 16)) for i in (1, 3, 5))
    return "#" + "".join(f"{round(b + (f - b) * amount):02X}" for b, f in pairs)


# Hovered colors: the normal ones, moved part of the way to the accent.
# Hovered colors: the normal ones, moved part of the way to the accent.
BUTTON_HOVER = blend(BUTTON, ACCENT, 0.28)
BUTTON_BORDER_HOVER = blend(BORDER, ACCENT, 0.85)
CARD_BORDER_HOVER = blend(BORDER, ACCENT, 0.55)
TAB_HOVER = blend(CARD, ACCENT, 0.18)
SWITCH_OFF_HOVER = blend(SWITCH_OFF, ACCENT, 0.35)
