"""`files-to-prompt --tui`, with a stand-in for the selection screen."""

import json
import os
import re
import select as select_module
import subprocess
import sys
import time

import pytest
from click.testing import CliRunner

from files_to_prompt.cli import cli


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "proj").mkdir()
    (tmp_path / "proj/a.py").write_text("print('a')")
    (tmp_path / "proj/b.txt").write_text("Contents of b")
    (tmp_path / "proj/c.txt").write_text("Contents of c")
    return tmp_path


@pytest.fixture
def select(monkeypatch):
    "Replace the selection screen; returns the calls it received"

    def install(selection):
        calls = []

        def stand_in(root, **options):
            calls.append((root, options))
            return selection

        monkeypatch.setattr("files_to_prompt.selection.select_files", stand_in)
        return calls

    return install


def run(*args, **kwargs):
    return CliRunner().invoke(cli, ["--tui", *args], **kwargs)


def test_output_contains_exactly_the_selection(project, select):
    select(["proj/a.py", "proj/c.txt"])
    result = run("proj")
    assert result.exit_code == 0
    assert result.output == (
        "proj/a.py\n---\nprint('a')\n\n---\nproj/c.txt\n---\nContents of c\n\n---\n"
    )


def test_folder_defaults_to_current_directory(project, select):
    calls = select([])
    run()
    run("proj")
    assert [root for root, _ in calls] == [".", "proj"]


def test_filter_options_reach_the_selection_screen(project, select):
    calls = select([])
    run("proj", "-e", "py", "--ignore", "b*", "--ignore-files-only", "--include-hidden")
    assert calls == [
        (
            "proj",
            {
                "extensions": ("py",),
                "ignore_patterns": ("b*",),
                "ignore_files_only": True,
                "include_hidden": True,
            },
        )
    ]


def test_output_file(project, select):
    select(["proj/b.txt"])
    result = run("proj", "-o", "out.txt")
    assert result.exit_code == 0
    assert result.output == ""
    assert (project / "out.txt").read_text() == (
        "proj/b.txt\n---\nContents of b\n\n---\n"
    )


@pytest.mark.parametrize(
    "flags,expected",
    (
        (
            ["-c"],
            '<documents>\n<document index="1">\n<source>proj/a.py</source>\n'
            "<document_content>\nprint('a')\n</document_content>\n</document>\n"
            "</documents>\n",
        ),
        (["-m"], "proj/a.py\n```python\nprint('a')\n```\n"),
        (["-n"], "proj/a.py\n---\n1  print('a')\n\n---\n"),
    ),
)
def test_formatting_flags(project, select, flags, expected):
    select(["proj/a.py"])
    assert run("proj", *flags).output == expected


def test_gitignore_plays_no_part(project, select):
    (project / "proj/.gitignore").write_text("*.txt\n")
    select(["proj/b.txt"])
    assert "Contents of b" in run("proj").output


def test_notebooks_are_cleared(project, select):
    cell = {
        "cell_type": "code",
        "metadata": {},
        "execution_count": 1,
        "outputs": [{"output_type": "stream", "name": "stdout", "text": "RUN RESULT"}],
        "source": "1 + 1",
    }
    notebook = {"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": [cell]}
    (project / "proj/n.ipynb").write_text(json.dumps(notebook))
    select(["proj/n.ipynb"])
    output = run("proj").output
    assert "1 + 1" in output
    assert "RUN RESULT" not in output


def test_cancel_produces_no_output_and_no_file(project, select):
    select(None)
    result = run("proj", "-c", "-o", "out.txt")
    assert result.exit_code == 0
    assert result.output == ""
    assert not (project / "out.txt").exists()


@pytest.mark.parametrize("flags", ([], ["-c"], ["-m"]))
def test_empty_selection_produces_no_content(project, select, flags):
    select([])
    result = run("proj", *flags)
    assert result.exit_code == 0
    assert result.output == ""


@pytest.mark.parametrize(
    "args,stdin",
    (
        (["proj/a.py"], None),
        (["proj", "."], None),
        ([], "proj"),
        (["proj"], "proj/a.py"),
    ),
)
def test_anything_but_one_folder_is_a_usage_error(project, select, args, stdin):
    calls = select(["proj/a.py"])
    result = run(*args, input=stdin)
    assert result.exit_code == 2
    assert "--tui takes exactly one folder" in result.output
    assert calls == []


def test_missing_extra_names_the_install_command(project, monkeypatch):
    for name in list(sys.modules):
        if name.split(".")[0] == "textual":
            monkeypatch.setitem(sys.modules, name, None)
    monkeypatch.setitem(sys.modules, "textual", None)
    monkeypatch.delitem(sys.modules, "files_to_prompt.selection", raising=False)
    result = run("proj")
    assert result.exit_code == 2
    assert "pip install 'files-to-prompt[tui]'" in result.output


class Terminal:
    """Runs the command on a real terminal, with only stdout redirected."""

    def __init__(self, *args, rows):
        import fcntl
        import pty
        import struct
        import termios

        self.master, terminal = pty.openpty()
        fcntl.ioctl(terminal, termios.TIOCSWINSZ, struct.pack("HHHH", rows, 100, 0, 0))
        env = {k: v for k, v in os.environ.items() if k not in ("COLUMNS", "LINES")}
        self.process = subprocess.Popen(
            [sys.executable, "-m", "files_to_prompt", *args],
            stdin=terminal,
            stderr=terminal,
            stdout=subprocess.PIPE,
            env={**env, "TERM": "xterm-256color"},
        )
        os.close(terminal)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.process.kill()
        self.process.communicate()
        os.close(self.master)

    def press(self, keys):
        os.write(self.master, keys)

    def read(self, timeout):
        "Newly drawn bytes, or nothing if the timeout passed or the command exited"
        if not select_module.select([self.master], [], [], max(timeout, 0))[0]:
            return b""
        try:
            return os.read(self.master, 65536)
        except OSError:
            return b""

    def wait_for(self, pattern, timeout=10):
        "Wait until something matching pattern is drawn from now on"
        deadline = time.monotonic() + timeout
        drawn = b""
        while not re.search(pattern, drawn):
            new = self.read(deadline - time.monotonic())
            assert new, f"{pattern} was not drawn"
            drawn += new

    def finish(self):
        "Exit code and stdout"
        while self.read(10):
            pass
        stdout = self.process.communicate(timeout=10)[0]
        return self.process.returncode, stdout


@pytest.mark.skipif(os.name == "nt", reason="needs a pseudo-terminal")
def test_piped_output_is_free_of_the_tui(project):
    with Terminal("proj", "--tui", "-e", "py", rows=40) as terminal:
        terminal.wait_for(rb"a\.py")
        terminal.press(b" ")
        terminal.wait_for(rb"\[x\]")
        terminal.press(b"\r")
        assert terminal.finish() == (0, b"proj/a.py\n---\nprint('a')\n\n---\n")


@pytest.mark.skipif(os.name == "nt", reason="needs a pseudo-terminal")
def test_tui_fills_the_terminal_when_output_is_piped(project):
    for i in range(50):
        (project / f"proj/{i:02}.txt").write_text("text")
    with Terminal("proj", "--tui", rows=40) as terminal:
        terminal.wait_for(rb"00\.txt")
        terminal.press(b" ")
        terminal.wait_for(rb"\[x\]")
        # Without the terminal's size, Textual falls back to 24 rows
        terminal.press(b"\x1b[B" * 32)
        terminal.wait_for(rb"\x1b\[33;\d+H")
        terminal.press(b"q")
        assert terminal.finish() == (0, b"")
