"""
Pick files from a folder in the terminal.

Requires the optional `tui` extra, so only import this module for --tui.
"""

import os
import sys
from contextlib import contextmanager
from fnmatch import fnmatch

import click
from rich.text import Text
from textual.app import App
from textual.binding import Binding
from textual.widgets import Footer, Tree

ALWAYS_HIDDEN_FOLDERS = ("node_modules", "__pycache__")

TICKED = "[x]"
PARTLY_TICKED = "[~]"
UNTICKED = "[ ]"


def select_files(root, **filters):
    """
    Let the user tick files below the folder root. Takes the same filters as
    build_tree().

    Returns the paths of the ticked files in tree order, or None if cancelled.
    """
    if not (sys.__stdin__.isatty() and sys.__stderr__.isatty()):
        raise click.UsageError("--tui needs an interactive terminal")
    app = SelectionApp(root, **filters)
    with _stdout_untouched():
        selection = app.run()
    if app.return_code:
        # Textual has already printed the traceback
        sys.exit(app.return_code)
    return selection


@contextmanager
def _stdout_untouched():
    """
    Keep Textual away from stdout, which may be piped. It draws there on
    Windows, and on every platform uses it to find the size of the terminal.
    """
    stdout = sys.__stdout__
    sys.__stdout__ = sys.__stderr__
    try:
        yield
    finally:
        sys.__stdout__ = stdout


class Entry:
    """A file or folder in the tree. Only files store whether they are ticked."""

    def __init__(self, name, path, children=None):
        self.name = name
        self.path = path
        self.is_folder = children is not None
        self.children = children or []
        self._ticked = False

    def files(self):
        "Every file at or below this entry, in tree order"
        if not self.is_folder:
            yield self
        for child in self.children:
            yield from child.files()

    @property
    def state(self):
        ticked = {file._ticked for file in self.files()}
        if ticked == {True}:
            return TICKED
        return PARTLY_TICKED if True in ticked else UNTICKED

    def toggle(self):
        ticked = self.state != TICKED
        for file in self.files():
            file._ticked = ticked

    def selection(self):
        return [file.path for file in self.files() if file._ticked]


def build_tree(
    root,
    extensions=(),
    ignore_patterns=(),
    ignore_files_only=False,
    include_hidden=False,
):
    "Return the Entry for the folder root, containing only what can be picked"

    def is_shown(item, is_folder):
        if item.name.startswith(".") and not include_hidden:
            return False
        if not (is_folder and ignore_files_only) and any(
            fnmatch(item.name, pattern) for pattern in ignore_patterns
        ):
            return False
        if is_folder:
            return item.name not in ALWAYS_HIDDEN_FOLDERS
        if extensions and not item.name.endswith(tuple(extensions)):
            return False
        return item.is_file() and _is_text(item.path)

    def children_of(folder):
        try:
            with os.scandir(folder) as items:
                items = sorted(items, key=lambda item: item.name)
        except OSError:
            return []  # a normal run skips unreadable folders too
        children = []
        for item in items:
            # Like a normal run, don't follow symlinks to folders
            is_folder = item.is_dir(follow_symlinks=False)
            if not is_shown(item, is_folder):
                continue
            path = os.path.join(folder, item.name)
            if not is_folder:
                children.append(Entry(item.name, path))
            else:
                grandchildren = children_of(path)
                if grandchildren:
                    children.append(Entry(item.name, path, grandchildren))
        return children

    return Entry(root, root, children_of(root))


def _is_text(path):
    try:
        with open(path, "rb") as f:
            return b"\0" not in f.read(8192)
    except OSError:
        return False


class EntryTree(Tree, inherit_bindings=False):
    """An always expanded tree of entries with tick markers."""

    BINDINGS = [
        Binding("up", "cursor_up", "Up"),
        Binding("down", "cursor_down", "Down"),
    ]

    def __init__(self, entry):
        super().__init__(Text(entry.name), data=entry)
        self.auto_expand = False
        self._add_children(self.root)

    def _add_children(self, node):
        node.expand()
        for child in node.data.children:
            child_node = node.add(
                Text(child.name), data=child, allow_expand=child.is_folder
            )
            self._add_children(child_node)

    def render_label(self, node, base_style, style):
        # File names may contain anything, including terminal escape codes
        name = "".join(c if c.isprintable() else "\ufffd" for c in node.data.name)
        return Text(f"{node.data.state} {name}", style=style)

    def toggle_highlighted(self):
        node = self.cursor_node
        node.data.toggle()
        self._refresh_below(node)
        while node.parent:
            node = node.parent
            node.refresh()

    def _refresh_below(self, node):
        node.refresh()
        for child in node.children:
            self._refresh_below(child)


class SelectionApp(App):
    """
    Returns the paths of the ticked files, or None if cancelled. Takes the
    same arguments as build_tree().
    """

    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("space", "toggle", "Tick/untick"),
        Binding("enter", "confirm", "Confirm"),
        Binding("q,escape", "cancel", "Cancel"),
    ]

    def __init__(self, root, **filters):
        super().__init__()
        self._root_entry = build_tree(root, **filters)

    def compose(self):
        yield EntryTree(self._root_entry)
        yield Footer()

    def on_mount(self):
        tree = self.query_one(EntryTree)
        tree.focus()
        tree.cursor_line = 0

    def action_toggle(self):
        self.query_one(EntryTree).toggle_highlighted()

    def action_confirm(self):
        self.exit(self._root_entry.selection())

    def action_cancel(self):
        self.exit(None)
