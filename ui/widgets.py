"""The app's own controls. None of them is a standard Windows button.

Every animation is a Fade: a handful of short steps that ends by itself, so a
window that nobody touches has no animation timers.
"""

from __future__ import annotations

import tkinter as tk
from collections import deque
from collections.abc import Callable, Iterable
from tkinter import font as tkfont
from typing import Any, Literal, TypeAlias

from ui.canvas_bg import Backdrop
from ui.drawing import RoundBox, make_image, rounded_coverage
from ui.theme import (
    ACCENT, ACCENT_HOVER, AMBER, BG, BORDER, BUTTON, BUTTON_BORDER_HOVER,
    BUTTON_HOVER, BUTTON_RADIUS, CARD, CARD_BORDER_HOVER, CARD_RADIUS, FONT,
    FONT_BOLD, GAP, GLOW, MARGIN, PAD_X, PAD_Y, SWITCH_OFF,
    SWITCH_OFF_HOVER, TAB_HOVER, TEXT, TEXT_DIM, blend, px)

Command = Callable[[], object]
Event: TypeAlias = "tk.Event[tk.Misc]"


class Fade:
    """A short transition for one widget.

    paint(amount) draws it, from 0 (normal) to 1 (hovered or just clicked).
    There is never more than one pending timer, and none once it has finished.
    """

    STEPS = 6
    STEP_MS = 16

    def __init__(self, widget: tk.Misc, paint: Callable[[float], None]) -> None:
        self.widget, self.paint = widget, paint
        self.level = self.target = 0
        self.job: str | None = None
        widget.bind("<Destroy>", lambda _e: self.cancel(), add="+")

    @property
    def amount(self) -> float:
        return self.level / self.STEPS

    def to(self, on: bool) -> None:
        self.cancel()
        self.target = self.STEPS if on else 0
        self._step()

    def flash(self) -> None:
        """Jump to the end and fade back."""
        self.level = self.STEPS
        self.paint(1.0)
        self.to(False)

    def cancel(self) -> None:
        if self.job is not None:
            self.widget.after_cancel(self.job)
            self.job = None

    def _step(self) -> None:
        self.job = None
        if self.level == self.target:
            return
        self.level += 1 if self.target > self.level else -1
        self.paint(self.amount)
        if self.level != self.target:
            self.job = self.widget.after(self.STEP_MS, self._step)


# --------------------------------------------------------------------------
# Text
# --------------------------------------------------------------------------
def label(
    parent: tk.Misc, text: str | tk.StringVar = "", color: str = TEXT,
    font: tuple[Any, ...] = FONT, **options: Any,
) -> tk.Label:
    if isinstance(text, tk.StringVar):
        options["textvariable"] = text
    else:
        options["text"] = text
    return tk.Label(
        parent, bg=parent["bg"], fg=color, font=font, anchor="w",
        justify="left", bd=0, **options,
    )


def update_label(widget: tk.Label, **options: str) -> None:
    """Change a label only where it differs, so nothing repaints for free."""
    changed: dict[str, Any] = {
        k: v for k, v in options.items() if str(widget[k]) != v}
    if changed:
        widget.config(**changed)


def update_text(variable: tk.StringVar, text: str) -> None:
    if variable.get() != text:
        variable.set(text)


class Field(tk.Canvas):
    """A text box with rounded corners. Its border lights up while in use."""

    def __init__(
        self, parent: tk.Misc, width: int, on_enter: Command, justify: str = "left",
        small: bool = False,
    ) -> None:
        back = parent["bg"]
        super().__init__(parent, bg=back, highlightthickness=0, bd=0, width=1, height=1)
        self.box = RoundBox(self, px(BUTTON_RADIUS), back)
        self.note: tk.Label | None = None  # shows what is wrong, once needed
        self.focused = False
        options: Any = {"justify": justify}
        self.entry = tk.Entry(
            self, width=width, font=FONT, bg=BG, fg=TEXT, insertbackground=TEXT,
            relief="flat", bd=0, highlightthickness=0, readonlybackground=BG,
            selectbackground=ACCENT, selectforeground=TEXT, **options)
        self.entry.pack(
            padx=px(9), pady=px(3 if small else 6), fill="x", expand=True)
        self.entry.bind("<Return>", lambda _e: on_enter())
        self.entry.bind("<FocusIn>", lambda _e: self._focus(True))
        self.entry.bind("<FocusOut>", lambda _e: self._focus(False))
        self.entry.bind("<Key>", self._on_key)
        self.bind("<Configure>", lambda e: self.box.resize(e.width, e.height))
        self.error = ""
        self._paint()

    def _focus(self, focused: bool) -> None:
        self.focused = focused
        self._paint()

    def _paint(self) -> None:
        normal = ACCENT_HOVER if self.focused else BORDER
        self.box.paint(BG, AMBER if self.error else normal)

    def _on_key(self, event: Event) -> None:
        if event.keysym != "Return":  # that one checks the text again
            self.complain("")

    def complain(self, error: str) -> None:
        """Mark the text as wrong and say why in .note, or clear that with ''."""
        if error != self.error:
            self.error = error
            self._paint()
            if self.note is not None:
                self.note.config(text=error)

    def get(self) -> str:
        return self.entry.get()

    def show(self, text: str, locked: bool = False) -> None:
        self.complain("")
        self.entry.config(state="normal")
        self.entry.delete(0, "end")
        self.entry.insert(0, text)
        if locked:
            self.entry.config(state="readonly")


class FieldNote(tk.Label):
    """What is wrong with a field, on a line of its own. Hidden while empty."""

    def __init__(self, parent: tk.Misc, side: Literal["w", "e"] = "e") -> None:
        self.side = side
        super().__init__(parent, bg=parent["bg"], fg=AMBER, font=FONT, bd=0)

    def config(self, **options: Any) -> None:  # type: ignore[override]
        super().config(**options)
        if "text" in options:
            if options["text"]:
                self.pack(anchor=self.side, pady=(px(4), 0))
            else:
                self.pack_forget()


# --------------------------------------------------------------------------
# Buttons
# --------------------------------------------------------------------------
class RoundButton(tk.Canvas):
    """A rounded button. It glows while hovered and dips when pressed."""

    def __init__(
        self, parent: tk.Misc, text: str, command: Command, selected: bool = False,
        small: bool = False,
    ) -> None:
        back = parent["bg"]
        self.face = tkfont.Font(root=parent, font=FONT)
        self.pad = px(9 if small else 14)
        height = self.face.metrics("linespace") + 2 * px(3 if small else 6)
        super().__init__(
            parent, width=self._width(text), height=height, bg=back, bd=0,
            highlightthickness=0, cursor="hand2", takefocus=1)
        self.command = command
        self.text = text
        self.focused = self.pressed = False
        self.selected = selected
        self.box = RoundBox(self, px(BUTTON_RADIUS), back)
        self.words = self.create_text(0, 0, text=text, font=FONT, fill=TEXT)
        self.fade = Fade(self, self._paint)
        self.bind("<Configure>", self._on_resize)
        self.bind("<Enter>", lambda _e: self.fade.to(True))
        self.bind("<Leave>", lambda _e: self.fade.to(False))
        self.bind("<FocusIn>", lambda _e: self._focus(True))
        self.bind("<FocusOut>", lambda _e: self._focus(False))
        self.bind("<ButtonPress-1>", lambda _e: self._press(True))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<space>", lambda _e: self.invoke())
        self.bind("<Return>", lambda _e: self.invoke())
        self._paint(0.0)

    def _width(self, text: str) -> int:
        return self.face.measure(text) + 2 * self.pad

    def set_text(self, text: str) -> None:
        if text != self.text:
            self.text = text
            self.itemconfig(self.words, text=text)
            self.config(width=self._width(text))

    def select(self, selected: bool) -> None:
        """Show the button in the accent color while it is selected."""
        self.selected = selected
        self._paint(self.fade.amount)

    def invoke(self) -> None:
        self.command()  # last: it may remove this button

    def _on_resize(self, event: Event) -> None:
        self.box.resize(event.width, event.height)
        self._place_text()

    def _place_text(self) -> None:
        dip = px(1) if self.pressed else 0
        self.coords(
            self.words, self.winfo_width() // 2, self.winfo_height() // 2 + dip)

    def _press(self, pressed: bool) -> None:
        self.pressed = pressed
        self._place_text()
        self._paint(self.fade.amount)

    def _release(self, event: Event) -> None:
        was_pressed = self.pressed
        self._press(False)
        inside = (
            0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height())
        if was_pressed and inside:
            self.invoke()

    def _focus(self, focused: bool) -> None:
        self.focused = focused
        self._paint(self.fade.amount)

    def _paint(self, amount: float) -> None:
        if self.selected:
            fill, border = blend(ACCENT, ACCENT_HOVER, amount), ACCENT_HOVER
        else:
            fill = blend(BUTTON, BUTTON_HOVER, amount)
            border = blend(BORDER, BUTTON_BORDER_HOVER, amount)
        if self.pressed:
            fill = blend(fill, GLOW, 0.3)
        if self.focused or self.pressed:
            border = GLOW
        self.box.paint(fill, border)


class ChoiceButton(RoundButton):
    """A small button that steps through a few values when clicked."""

    def __init__(self, parent: tk.Misc, choices: dict[str, str]) -> None:
        self.choices = choices  # value -> text
        self.value = next(iter(choices))
        super().__init__(parent, max(choices.values(), key=len), self._next, small=True)
        self.show(self.value)

    def _width(self, text: str) -> int:
        # Always wide enough for the longest choice, so nothing jumps around.
        return max(super(ChoiceButton, self)._width(t) for t in self.choices.values())

    def show(self, value: str) -> None:
        self.value = value if value in self.choices else next(iter(self.choices))
        self.set_text(self.choices[self.value])
        self.select(self.value != next(iter(self.choices)))

    def _next(self) -> None:
        values = list(self.choices)
        self.show(values[(values.index(self.value) + 1) % len(values)])


class Switch(tk.Canvas):
    """ON/OFF switch. command() decides what happens; show() sets the look.

    The knob and the corners are images. The track between them is just the
    canvas's own color, so a fade costs one color change per step.
    """

    _images: dict[str, tuple[tk.PhotoImage, tk.PhotoImage]] = {}

    def __init__(self, parent: tk.Misc, command: Command) -> None:
        self.wide, self.high, self.gap = px(40), px(22), px(3)
        super().__init__(
            parent, width=self.wide, height=self.high, bd=0, highlightthickness=0,
            cursor="hand2", takefocus=1)
        back = parent["bg"]
        if back not in Switch._images:
            Switch._images[back] = self._draw(back)
        corners, knob = Switch._images[back]
        self.create_image(0, 0, image=corners, anchor="nw")
        self.knob = self.create_image(self.gap, self.gap, image=knob, anchor="nw")
        self.enabled = self.focused = False
        self.hover, self.slide = Fade(self, self._paint), Fade(self, self._paint)
        for event in ("<Button-1>", "<space>", "<Return>"):
            self.bind(event, lambda _e: command())
        self.bind("<Enter>", lambda _e: self.hover.to(True))
        self.bind("<Leave>", lambda _e: self.hover.to(self.focused))
        self.bind("<FocusIn>", lambda _e: self._focus(True))
        self.bind("<FocusOut>", lambda _e: self._focus(False))
        self._paint()

    @classmethod
    def forget_images(cls) -> None:
        cls._images.clear()

    def _draw(self, back: str) -> tuple[tk.PhotoImage, tk.PhotoImage]:
        width, height, knob = self.wide, self.high, self.high - 2 * self.gap
        return (
            make_image(self, width, height, [
                (lambda x, y: 1 - rounded_coverage(
                    x, y, 0, 0, width, height, height / 2), back)]),
            make_image(self, knob, knob, [
                (lambda x, y: rounded_coverage(
                    x, y, 0, 0, knob, knob, knob / 2), "#FFFFFF")]))

    def _focus(self, focused: bool) -> None:
        self.focused = focused
        self.hover.to(focused)

    def _paint(self, _amount: float = 0.0) -> None:
        on, hover = self.slide.amount, self.hover.amount
        self.config(bg=blend(
            blend(SWITCH_OFF, SWITCH_OFF_HOVER, hover),
            blend(ACCENT, ACCENT_HOVER, hover), on))
        travel = self.wide - self.high
        self.coords(self.knob, self.gap + round(travel * on), self.gap)

    def show(self, enabled: bool) -> None:
        self.enabled = enabled
        if self.winfo_viewable():
            self.slide.to(enabled)
        else:  # nobody sees it, so skip the animation
            self.slide.cancel()
            self.slide.level = self.slide.target = Fade.STEPS if enabled else 0
            self._paint()


# --------------------------------------------------------------------------
# Cards
# --------------------------------------------------------------------------
class Card(tk.Canvas):
    """A rounded panel. Put its content in .body.

    The border fades toward the accent while the pointer is over the card.
    With on_click(), the whole card also works as a button.
    """

    def __init__(self, parent: tk.Misc, pad_y: int = PAD_Y) -> None:
        back = parent["bg"]
        super().__init__(parent, bg=back, highlightthickness=0, bd=0, width=1, height=1)
        self.box = RoundBox(self, px(CARD_RADIUS), back)
        self.body = tk.Frame(self, bg=CARD)
        self.body.pack(fill="both", expand=True, padx=px(PAD_X), pady=px(pad_y))
        self.selected = False
        self.hover, self.click = Fade(self, self._paint), Fade(self, self._paint)
        self.fill = CARD
        self.bind("<Configure>", lambda e: self.box.resize(e.width, e.height))
        self.bind("<Enter>", lambda _e: self.hover.to(True))
        self.bind("<Leave>", self._on_leave)
        self._paint()

    def _on_leave(self, event: Event) -> None:
        # Moving onto something inside the card also counts as leaving it.
        x, y = event.x_root - self.winfo_rootx(), event.y_root - self.winfo_rooty()
        self.hover.to(0 <= x < self.winfo_width() and 0 <= y < self.winfo_height())

    def on_click(self, command: Command) -> None:
        """Call this once the content is in place."""
        def run(_event: Event) -> None:
            self.click.flash()
            command()

        for widget in (self, self.body, *self.body.winfo_children()):
            widget.bind("<Button-1>", run, add="+")
            widget["cursor"] = "hand2"

    def select(self, selected: bool) -> None:
        self.selected = selected
        self._paint()

    def _paint(self, _amount: float = 0.0) -> None:
        tint = max(0.16 if self.selected else 0.0, 0.34 * self.click.amount)
        fill = blend(CARD, ACCENT, tint)
        border = blend(BORDER, CARD_BORDER_HOVER, self.hover.amount)
        self.box.paint(fill, ACCENT_HOVER if self.selected else border)
        if fill != self.fill:
            self.fill = fill
            options: dict[str, Any] = {"bg": fill}
            for widget in (self.body, *self.body.winfo_children()):
                if isinstance(widget, (tk.Frame, tk.Label)):
                    widget.config(**options)


def card(parent: tk.Misc) -> tk.Frame:
    """A full-width card, stacked below the one before it. Returns its body."""
    panel = Card(parent)
    panel.pack(fill="x", padx=px(MARGIN), pady=(0, px(GAP)))
    return panel.body


# --------------------------------------------------------------------------
# Live numbers
# --------------------------------------------------------------------------
class GlowBar(tk.Canvas):
    """A progress bar with a soft glow. It turns amber from 90%."""

    HEIGHT, CORE = 17, 5
    STEP_MS = 30

    def __init__(self, parent: tk.Misc) -> None:
        self.high, self.core = px(self.HEIGHT) | 1, px(self.CORE) | 1  # both odd
        self.middle = self.high // 2
        super().__init__(
            parent, bg=parent["bg"], height=self.high, width=px(60), bd=0,
            highlightthickness=0)
        self.value = self.target = 0.0
        self.color = ""
        self.job: str | None = None
        self.caps: dict[str, tuple[tk.PhotoImage, tk.PhotoImage]] = {}
        self.track = self.create_line(
            0, 0, 0, 0, width=self.core, fill=SWITCH_OFF, capstyle="round")
        self.rows = [self.create_line(0, 0, 0, 0) for _ in range(self.high)]
        self.ends = [self.create_image(0, 0, anchor=side) for side in ("ne", "nw")]
        self.placed = (-1, -1, -1)  # what is on screen now
        self.bind("<Configure>", lambda _e: self._place())
        self.bind("<Destroy>", lambda _e: self._cancel(), add="+")
        self._recolor(ACCENT_HOVER)

    def _light(self, distance: float) -> tuple[float, float]:
        """How strong the glow and the solid core are, this far from the middle."""
        edge = self.core / 2
        glow = max(0.0, 1 - distance / (self.middle + 0.5)) ** 2 * 0.6
        return glow, min(max(edge + 0.5 - distance, 0.0), 1.0)

    def _recolor(self, color: str) -> None:
        if color == self.color:
            return
        self.color = color
        if color not in self.caps:
            size, middle = self.middle + 1, self.middle

            def layers(flip: bool) -> list[tuple[Callable[[int, int], float], str]]:
                def distance(x: int, y: int) -> float:
                    across = size - 1 - x if flip else x
                    return float((across ** 2 + (y - middle) ** 2) ** 0.5)
                return [
                    (lambda x, y: self._light(distance(x, y))[0], color),
                    (lambda x, y: self._light(distance(x, y))[1], color)]

            self.caps[color] = (
                make_image(self, size, self.high, layers(True)),
                make_image(self, size, self.high, layers(False)))
        for y, row in enumerate(self.rows):
            glow, core = self._light(abs(y - self.middle))
            self.itemconfig(row, fill=blend(self["bg"], color, max(glow, core)))
        for end, image in zip(self.ends, self.caps[color]):
            self.itemconfig(end, image=image)

    def show(self, fraction: float) -> None:
        """Glide to a value from 0 to 1."""
        self.target = min(max(fraction, 0.0), 1.0)
        self._recolor(AMBER if fraction >= 0.9 else ACCENT_HOVER)
        self._cancel()
        if self.winfo_viewable():
            self._glide()
        else:
            self.value = self.target
            self._place()

    def _cancel(self) -> None:
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None

    def _glide(self) -> None:
        self.job = None
        gap = self.target - self.value
        if abs(gap) < 0.004:
            self.value = self.target
        else:
            self.value += gap * 0.4
            self.job = self.after(self.STEP_MS, self._glide)
        self._place()

    def _place(self) -> None:
        start, end = self.middle, self.winfo_width() - self.middle - 1
        now = start + round((end - start) * self.value) if self.value > 0.002 else -1
        if self.placed == (start, end, now):
            return  # it would not move by even one pixel
        self.placed = (start, end, now)
        shown = "hidden" if now < 0 else "normal"
        self.coords(self.track, start, self.middle, end, self.middle)
        for y, row in enumerate(self.rows):
            self.coords(row, start, y, now, y)
        self.coords(self.ends[0], start, 0)
        self.coords(self.ends[1], now, 0)
        for item in (*self.rows, *self.ends):
            self.itemconfig(item, state=shown)


class Sparkline(tk.Canvas):
    """The last two minutes of one number, from 0 to 100."""

    POINTS = 60

    def __init__(self, parent: tk.Misc) -> None:
        back = parent["bg"]
        super().__init__(
            parent, bg=back, height=px(30), width=px(60), bd=0, highlightthickness=0)
        self.history: deque[float] = deque(maxlen=self.POINTS)
        self.area = self.create_polygon(
            0, 0, 0, 0, fill=blend(back, ACCENT, 0.22), width=0)
        self.line = self.create_line(0, 0, 0, 0, fill=ACCENT_HOVER, width=px(1.4))
        self.bind("<Configure>", lambda _e: self._place())

    def add(self, value: float) -> None:
        self.history.append(min(max(value, 0.0), 100.0))
        self._place()

    def _place(self) -> None:
        width, height = self.winfo_width() - 1, self.winfo_height() - px(2)
        if len(self.history) < 2:
            return
        step = width / (self.POINTS - 1)
        left = width - step * (len(self.history) - 1)
        line = [
            value for index, amount in enumerate(self.history)
            for value in (left + index * step, height * (1 - amount / 100) + 1)]
        self.coords(self.line, *line)
        self.coords(self.area, left, height + 1, *line, width, height + 1)


class TabBar(tk.Frame):
    """Fixed categories that look like browser tabs."""

    def __init__(
        self, parent: tk.Misc, names: Iterable[str], on_select: Callable[[str], None],
    ) -> None:
        super().__init__(parent, bg=CARD)
        width, height, radius = px(116), px(34), px(9)
        # Only the two top corners are painted, in the strip's color. The rest
        # is see-through, so a tab's color is just the label's background. The
        # shape is taller than the image, which keeps the bottom square.
        self.corners = make_image(self, width, height, [
            (lambda x, y: 1 - rounded_coverage(
                x, y, 0, 0, width, height * 2, radius), CARD),
        ])
        self.active = ""
        self.tabs: dict[str, tk.Label] = {}
        self.fades: dict[str, Fade] = {}
        for name in names:
            tab = tk.Label(
                self, text=name, image=self.corners, compound="center",
                font=FONT, bd=0, padx=0, pady=0, highlightthickness=0,
                cursor="hand2",
            )
            self.tabs[name] = tab
            self.set_visible(name, True)
            self.fades[name] = self._connect(name, tab, on_select)
            self._paint(name, 0)

    def _connect(
        self, name: str, tab: tk.Label, on_select: Callable[[str], None],
    ) -> Fade:
        fade = Fade(tab, lambda amount: self._paint(name, amount))
        tab.bind("<Button-1>", lambda _e: on_select(name))
        tab.bind("<Enter>", lambda _e: fade.to(True))
        tab.bind("<Leave>", lambda _e: fade.to(False))
        return fade

    def set_visible(self, name: str, visible: bool) -> None:
        """Show or hide a tab. A tab that comes back goes to the end."""
        if visible:
            first = name == next(iter(self.tabs))
            self.tabs[name].pack(
                side="left", padx=(px(8) if first else 0, px(2)), pady=(px(7), 0))
        else:
            self.tabs[name].pack_forget()

    def visible(self) -> list[str]:
        return [name for name, tab in self.tabs.items() if tab.winfo_manager()]

    def _paint(self, name: str, amount: float) -> None:
        if name == self.active:
            self.tabs[name].config(bg=BG, fg=TEXT)
        else:
            self.tabs[name].config(
                bg=blend(CARD, TAB_HOVER, amount), fg=blend(TEXT_DIM, TEXT, amount))

    def select(self, name: str) -> None:
        self.active = name
        for tab, fade in self.fades.items():
            self._paint(tab, fade.amount)


class ScrollArea(tk.Frame):
    """A tab whose cards can scroll. Put them in .inner, which has the stars.

    A slim scroll bar appears in the right margin only when it is needed.
    """

    def __init__(self, parent: tk.Misc, seed: int, height: int = 300) -> None:
        super().__init__(parent, bg=BG)
        self.canvas = tk.Canvas(
            self, bg=BG, highlightthickness=0, bd=0, height=px(height),
            yscrollcommand=self._moved, yscrollincrement=px(20))
        self.canvas.pack(side="left", fill="both", expand=True)
        self.thumb = tk.Frame(self, bg=SWITCH_OFF, cursor="arrow")
        self.thumb.bind("<B1-Motion>", self._drag)
        self.first, self.last = 0.0, 1.0
        self.inner = Backdrop(self.canvas, seed)
        self.window = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda _e: self._resized(), add="+")
        self.canvas.bind("<Configure>", lambda _e: self._resized())

    def fit(self) -> None:
        """Ask for the width that the content needs."""
        self.canvas.config(width=self.inner.winfo_reqwidth())

    def _resized(self) -> None:
        # At least as tall as the view, so the stars fill what is left over.
        width = self.canvas.winfo_width()
        height = max(self.inner.winfo_reqheight(), self.canvas.winfo_height())
        self.canvas.itemconfig(self.window, width=width, height=height)
        self.canvas.config(scrollregion=(0, 0, width, height))

    def _moved(self, first: float, last: float) -> None:
        self.first, self.last = float(first), float(last)
        if self.last - self.first >= 1:
            self.thumb.place_forget()
        else:
            self.thumb.place(
                relx=1, x=-px(11), width=px(6), rely=self.first,
                relheight=self.last - self.first)

    def _drag(self, event: Event) -> None:
        y = event.y_root - self.winfo_rooty() - self.thumb.winfo_height() / 2
        self.canvas.yview_moveto(y / max(self.winfo_height(), 1))

    def wheel(self, delta: int) -> None:
        if self.last - self.first < 1:
            self.canvas.yview_scroll(-1 if delta > 0 else 1, "units")


# --------------------------------------------------------------------------
# Settings rows
# --------------------------------------------------------------------------
Control = Callable[[tk.Misc], tk.Widget]


def heading(parent: tk.Misc, text: str) -> None:
    label(parent, text, TEXT_DIM).pack(
        anchor="w", padx=px(MARGIN), pady=(px(4), px(5)))


def setting(
    parent: tk.Misc, title: str, helper: str | tk.StringVar, make_control: Control,
    make_badge: Callable[[tk.Misc], tk.Label] | None = None,
) -> None:
    """One settings card: title and helper text left, control right.

    A badge next to the title can say how far a setting has got.
    """
    box = card(parent)
    make_control(box).pack(side="right", padx=(px(16), 0))
    if make_badge is None:
        label(box, title, font=FONT_BOLD).pack(anchor="w")
    else:
        title_row(box, title, make_badge).pack(fill="x")
    label(box, helper, TEXT_DIM).pack(anchor="w", pady=(px(2), 0))


def title_row(
    parent: tk.Misc, title: str, make_badge: Callable[[tk.Misc], tk.Label],
) -> tk.Frame:
    row = tk.Frame(parent, bg=parent["bg"])
    label(row, title, font=FONT_BOLD).pack(side="left")
    make_badge(row).pack(side="left", fill="x", expand=True, padx=(px(10), 0))
    return row


def button_row(parent: tk.Misc, buttons: Iterable[tuple[str, Command]]) -> tk.Frame:
    """Buttons side by side. Returns the row, not packed yet."""
    row = tk.Frame(parent, bg=parent["bg"])
    for text, command in buttons:
        RoundButton(row, text, command).pack(side="left", padx=(0, px(GAP)))
    return row
