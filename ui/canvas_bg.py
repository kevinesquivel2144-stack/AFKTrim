"""The starfield: a quiet backdrop behind the cards.

What it costs: each tick changes the color of one star, so Windows repaints a
few pixels. The timer only runs while the window is on screen and in front.
Switched off, there are no stars, no clouds and no timer.
"""

from __future__ import annotations

import random
import tkinter as tk

from core.scheduler import Repeater
from ui.drawing import cloud_image
from ui.theme import BG, NEBULA, STARS, blend, px


class Backdrop(tk.Canvas):
    """A canvas that holds a tab's cards. The stars show in the gaps.

    Cards are packed or gridded straight into it, like into a frame. Do not
    call config() on it afterwards: Tk would forget the size its cards need.
    """

    clouds: dict[str, tk.PhotoImage] = {}  # shared by every tab
    enabled = True
    AREA_PER_STAR = 6_500

    def __init__(self, parent: tk.Misc, seed: int = 1) -> None:
        super().__init__(parent, bg=BG, highlightthickness=0, bd=0)
        self.seed = seed
        self.stars: list[tuple[int, str, float]] = []  # item, color, brightness
        self.lit: dict[int, int] = {}                  # star index -> step
        self.area = (0, 0)
        self.bind("<Configure>", self._on_resize)

    def _on_resize(self, event: tk.Event[tk.Misc]) -> None:
        if (event.width, event.height) != self.area:
            self.area = (event.width, event.height)
            self.redraw()

    def redraw(self) -> None:
        """Draw the stars again, or remove them if they are switched off."""
        self.delete("sky")
        self.stars.clear()
        self.lit.clear()
        width, height = self.area
        if not Backdrop.enabled or width < 2:
            return
        if not Backdrop.clouds:
            Backdrop.clouds = {
                color: cloud_image(self, px(620), px(360), color, 0.13)
                for color in NEBULA}
        # The same seed gives the same sky, so resizing does not reshuffle it.
        dice = random.Random(self.seed)
        colors = list(Backdrop.clouds.values())
        for index in range(max(2, height // px(260))):
            self.create_image(
                dice.uniform(0.05, 0.95) * width, (index + 0.4) * px(260),
                image=colors[index % len(colors)], tags="sky")
        for _ in range(width * height // px(self.AREA_PER_STAR)):
            x, y = dice.random() * width, dice.random() * height
            size = px(dice.choice((1, 1, 1, 2)))
            color, brightness = dice.choice(STARS), dice.uniform(0.2, 0.75)
            item = self.create_rectangle(
                x, y, x + size, y + size, width=0, tags="sky",
                fill=blend(BG, color, brightness))
            self.stars.append((item, color, brightness))
        self.tag_lower("sky")

    def twinkle(self) -> None:
        """Move one star one step through a short glow."""
        if not self.stars:
            return
        if len(self.lit) < 2:
            self.lit[random.randrange(len(self.stars))] = 0
        index = next(iter(self.lit))
        step = self.lit.pop(index) + 1  # and to the back of the line
        item, color, brightness = self.stars[index]
        glow = max(0.0, 1 - abs(step - 3) / 3)  # up for 3 steps, down for 3
        self.itemconfig(
            item, fill=blend(BG, color, brightness + (1 - brightness) * glow))
        if step < 6:
            self.lit[index] = step


class Starfield:
    """Owns the one timer that animates whichever backdrop is on screen."""

    TICK_MS = 200

    def __init__(self, window: tk.Misc) -> None:
        self.current: Backdrop | None = None
        self.awake = False
        self.timer = Repeater(window, self.TICK_MS, self._tick)

    def show(self, backdrop: Backdrop | None) -> None:
        self.current = backdrop
        self._update()

    def set_awake(self, awake: bool) -> None:
        """False while the window is hidden, minimized or behind another."""
        self.awake = awake
        self._update()

    def set_enabled(self, enabled: bool, backdrops: list[Backdrop]) -> None:
        Backdrop.enabled = enabled
        for backdrop in backdrops:
            backdrop.redraw()
        self._update()

    def stop(self) -> None:
        self.timer.stop()

    def _update(self) -> None:
        if self.awake and Backdrop.enabled and self.current is not None:
            self.timer.start()
        else:
            self.timer.stop()

    def _tick(self) -> None:
        if self.current is not None:
            self.current.twinkle()
