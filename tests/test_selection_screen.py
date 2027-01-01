"""The selection screen, driven headlessly with key presses."""

import os

import pytest
from textual.widgets import Tree

from files_to_prompt.selection import SelectionApp


@pytest.fixture
def make(tmp_path, monkeypatch):
    "Create files under proj/ in a temporary current directory"
    monkeypatch.chdir(tmp_path)
    (tmp_path / "proj").mkdir()

    def make(*paths):
        for path in paths:
            file = tmp_path / "proj" / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("text")
        return tmp_path / "proj"

    return make


async def press(*keys, root="proj", **options):
    app = SelectionApp(root, **options)
    async with app.run_test() as pilot:
        await pilot.press(*keys)
    return app.return_value


async def everything(**options):
    "All files that can be reached by ticking the root"
    return await press("space", "enter", **options)


async def rows(*keys, **options):
    "The lines visible on screen after pressing keys"
    app = SelectionApp("proj", **options)
    async with app.run_test() as pilot:
        await pilot.press(*keys)
        await pilot.pause()
        tree = app.query_one(Tree)
        lines = [tree.render_line(y).text.strip() for y in range(tree.size.height)]
    return [line.lstrip("│├└─ ") for line in lines if line]


async def test_tick_files_returned_in_tree_order(make):
    make("a.txt", "b.txt", "c.txt")
    keys = ["down", "down", "down", "space", "up", "up", "space", "enter"]
    assert await press(*keys) == ["proj/a.txt", "proj/c.txt"]


async def test_toggling_a_file_twice_unticks_it(make):
    make("a.txt")
    assert await press("down", "space", "space", "enter") == []


async def test_enter_with_nothing_ticked_is_an_empty_selection(make):
    make("a.txt")
    assert await press("enter") == []


@pytest.mark.parametrize("key", ("q", "escape"))
async def test_cancel_returns_nothing(make, key):
    make("a.txt")
    assert await press("space", key) is None


async def test_folder_without_any_files(make):
    make()
    assert await rows() == ["[ ] proj"]
    assert await everything() == []


async def test_tree_is_expanded_and_sorted_at_each_level(make):
    make("z.txt", "b/y.txt", "b/deep/x.txt", "a.txt")
    assert await rows() == [
        "[ ] proj",
        "[ ] a.txt",
        "[ ] b",
        "[ ] deep",
        "[ ] x.txt",
        "[ ] y.txt",
        "[ ] z.txt",
    ]
    assert await everything() == [
        "proj/a.txt",
        "proj/b/deep/x.txt",
        "proj/b/y.txt",
        "proj/z.txt",
    ]


@pytest.mark.parametrize(
    "root,expected",
    (("proj", "proj/a.txt"), ("proj/", "proj/a.txt"), ("./proj", "./proj/a.txt")),
)
async def test_paths_keep_the_root_as_given(make, root, expected):
    make("a.txt")
    assert await everything(root=root) == [expected]


async def test_current_directory_as_root(make, monkeypatch):
    monkeypatch.chdir(make("a.txt"))
    assert await everything(root=".") == ["./a.txt"]


async def test_tick_folder_includes_subfolders(make):
    make("a/deep/x.txt", "a/y.txt", "z.txt")
    assert await press("down", "space", "enter") == ["proj/a/deep/x.txt", "proj/a/y.txt"]


async def test_untick_a_file_inside_a_ticked_folder(make):
    make("a/x.txt", "a/y.txt", "a/z.txt")
    keys = ["down", "space", "down", "down", "space", "enter"]
    assert await press(*keys) == ["proj/a/x.txt", "proj/a/z.txt"]


async def test_toggling_a_folder_twice_unticks_everything(make):
    make("a/deep/x.txt", "a/y.txt")
    assert await press("down", "space", "space", "enter") == []


async def test_space_on_a_partly_ticked_folder_ticks_all_of_it(make):
    make("a.txt", "b.txt")
    assert await press("down", "space", "up", "space", "enter") == [
        "proj/a.txt",
        "proj/b.txt",
    ]


async def test_folder_markers(make):
    make("a/deep/x.txt", "a/y.txt", "b/z.txt")
    # Tick deep/, which partly ticks a/ and the root
    assert await rows("down", "down", "space") == [
        "[~] proj",
        "[~] a",
        "[x] deep",
        "[x] x.txt",
        "[ ] y.txt",
        "[ ] b",
        "[ ] z.txt",
    ]
    assert await rows("space") == [
        "[x] proj",
        "[x] a",
        "[x] deep",
        "[x] x.txt",
        "[x] y.txt",
        "[x] b",
        "[x] z.txt",
    ]


async def test_ticking_every_file_ticks_the_folder(make):
    make("a.txt", "b.txt")
    assert (await rows("down", "space", "down", "space"))[0] == "[x] proj"


async def test_hidden_entries(make):
    make(".dot/x.txt", ".env", "a.txt")
    assert await everything() == ["proj/a.txt"]
    assert await everything(include_hidden=True) == [
        "proj/.dot/x.txt",
        "proj/.env",
        "proj/a.txt",
    ]


async def test_binary_files_are_not_shown(make):
    project = make("a.txt")
    (project / "data.npz").write_bytes(b"PK\x03\x04\x00\x00")
    (project / "late.txt").write_bytes(b"x" * 8191 + b"\0")
    (project / "later.txt").write_bytes(b"x" * 8192 + b"\0")
    assert await everything() == ["proj/a.txt", "proj/later.txt"]


async def test_always_hidden_folders(make):
    make("a.txt", "node_modules/x.js", "sub/__pycache__/x.txt", "sub/node_modules/y.js")
    assert await rows(include_hidden=True) == ["[ ] proj", "[ ] a.txt"]


async def test_ignore_patterns(make):
    make("build/x.txt", "sub/build.log", "sub/y.txt")
    assert await everything(ignore_patterns=("build*",)) == ["proj/sub/y.txt"]
    assert await everything(ignore_patterns=("build*",), ignore_files_only=True) == [
        "proj/build/x.txt",
        "proj/sub/y.txt",
    ]


async def test_extensions(make):
    make("a.py", "b.txt", "c.md", "docs/d.txt")
    assert await rows(extensions=("py", "md")) == ["[ ] proj", "[ ] a.py", "[ ] c.md"]


async def test_gitignore_is_not_read(make):
    (make("a.txt") / ".gitignore").write_text("*.txt\n")
    assert await everything() == ["proj/a.txt"]


async def test_names_are_shown_literally(make):
    make("[bold]a[red].txt")
    assert await rows() == ["[ ] proj", "[ ] [bold]a[red].txt"]


@pytest.mark.skipif(os.name == "nt", reason="names not allowed on Windows")
async def test_control_characters_in_names_are_not_sent_to_the_terminal(make):
    make("a\n\x1b[2J.txt")
    assert await rows() == ["[ ] proj", "[ ] a��[2J.txt"]
    assert await everything() == ["proj/a\n\x1b[2J.txt"]


@pytest.mark.skipif(os.name == "nt", reason="needs symlinks and FIFOs")
async def test_symlinked_folders_and_special_files_are_not_shown(make):
    project = make("a.txt")
    (project / "loop").symlink_to(project)
    (project / "broken").symlink_to("missing")
    (project / "link.txt").symlink_to("a.txt")
    os.mkfifo(str(project / "pipe"))
    assert await everything() == ["proj/a.txt", "proj/link.txt"]
