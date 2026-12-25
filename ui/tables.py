"""The table on the Processes tab."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Hashable, Sequence
from typing import NamedTuple

from ui.theme import CARD, TEXT_DIM, px
from ui.widgets import RoundButton, label, update_label


class Action(NamedTuple):
    text: str
    run: Callable[[], object]
    selected: bool = False


class Row(NamedTuple):
    key: Hashable
    cells: tuple[str, ...]
    actions: tuple[Action, ...]


class _Shown:
    """The widgets of one row that is on screen."""

    def __init__(self, parent: tk.Frame, cells: int, buttons: int) -> None:
        self.position = 0
        self.actions: tuple[Action, ...] = ()
        self.cells = [label(parent) for _ in range(cells)]
        self.buttons = [
            RoundButton(parent, "", self._runner(index), small=True)
            for index in range(buttons)]

    def _runner(self, index: int) -> Callable[[], object]:
        return lambda: self.actions[index].run()

    def destroy(self) -> None:
        for widget in (*self.cells, *self.buttons):
            widget.destroy()


class ProcessTable:
    """A table that keeps its rows between updates and changes only what differs.

    columns gives each title and least width, buttons each title and widest text.
    """

    def __init__(
        self, parent: tk.Misc, columns: Sequence[tuple[str, int]],
        buttons: Sequence[tuple[str, str]], empty_text: str,
    ) -> None:
        self.frame = tk.Frame(parent, bg=CARD)
        self.frame.pack(fill="x", pady=(px(6), 0))
        for column, (title, width) in enumerate(columns):
            self.frame.grid_columnconfigure(
                column, minsize=px(width), weight=1 if column == 0 else 0)
            label(self.frame, title, TEXT_DIM).grid(row=0, column=column, sticky="w")
        self.actions_column = len(columns)
        for column, (title, text) in enumerate(buttons, self.actions_column):
            if title:
                label(self.frame, title, TEXT_DIM).grid(
                    row=0, column=column, sticky="w", padx=(px(6), 0))
            # Reserve room for the widest text, even while there are no rows.
            sample = RoundButton(self.frame, text, lambda: None, small=True)
            width = sample.winfo_reqwidth() + px(6)
            self.frame.grid_columnconfigure(column, minsize=width)
            sample.destroy()
        self.empty = label(self.frame, empty_text, TEXT_DIM)
        self.rows: dict[Hashable, _Shown] = {}

    def show(self, rows: Sequence[Row]) -> None:
        wanted = {row.key for row in rows}
        for key in [key for key in self.rows if key not in wanted]:
            self.rows.pop(key).destroy()
        for position, row in enumerate(rows, 1):
            shown = self.rows.get(row.key)
            if shown is None or len(shown.buttons) != len(row.actions):
                if shown is not None:
                    shown.destroy()
                shown = self.rows[row.key] = _Shown(
                    self.frame, len(row.cells), len(row.actions))
            self._update(shown, row, position)
        if rows:
            self.empty.grid_forget()
        else:
            self.empty.grid(
                row=1, column=0, columnspan=self.actions_column, sticky="w",
                pady=(px(4), 0))

    def _update(self, shown: _Shown, row: Row, position: int) -> None:
        shown.actions = row.actions
        for cell, text in zip(shown.cells, row.cells):
            update_label(cell, text=text)
        for button, action in zip(shown.buttons, row.actions):
            button.set_text(action.text)
            if button.selected != action.selected:
                button.select(action.selected)
        if shown.position != position:
            shown.position = position
            for column, cell in enumerate(shown.cells):
                cell.grid(row=position, column=column, pady=px(3), sticky="w")
            for column, button in enumerate(shown.buttons, self.actions_column):
                button.grid(
                    row=position, column=column, pady=px(3), sticky="ew",
                    padx=(px(6), 0))
