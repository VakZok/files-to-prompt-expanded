import json

import pytest
from click.testing import CliRunner

from files_to_prompt.cli import cli

NOTEBOOK = {
    "cells": [
        {
            "cell_type": "markdown",
            "id": "intro",
            "metadata": {"tags": ["keep-out"]},
            "attachments": {"plot.png": {"image/png": "QkFTRTY0"}},
            "source": ["# Grüße 🎉\n", "![plot](attachment:plot.png)"],
        },
        {
            "cell_type": "code",
            "id": "code",
            "metadata": {"collapsed": True, "scrolled": False},
            "execution_count": 7,
            "outputs": [
                {"output_type": "stream", "name": "stdout", "text": ["RUN RESULT\n"]}
            ],
            "source": "print('hi')\nprint('ho')",
        },
        {
            "cell_type": "raw",
            "id": "raw",
            "metadata": {"format": "text/plain"},
            "attachments": {},
            "source": [],
        },
    ],
    "metadata": {
        "kernelspec": {"display_name": "Python 3", "name": "python3"},
        "language_info": {"name": "python", "version": "3.12.0"},
        "widgets": {"application/vnd.jupyter.widget-state+json": {"state": {}}},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}

# What Jupyter would save for the notebook above, minus the cleared parts
CLEARED = """\
{
 "cells": [
  {
   "cell_type": "markdown",
   "id": "intro",
   "metadata": {},
   "source": [
    "# Grüße 🎉\\n",
    "![plot](attachment:plot.png)"
   ]
  },
  {
   "cell_type": "code",
   "execution_count": null,
   "id": "code",
   "metadata": {},
   "outputs": [],
   "source": "print('hi')\\nprint('ho')"
  },
  {
   "cell_type": "raw",
   "id": "raw",
   "metadata": {},
   "source": []
  }
 ],
 "metadata": {
  "language_info": {
   "name": "python"
  }
 },
 "nbformat": 4,
 "nbformat_minor": 5
}
"""


def invoke(args, **kwargs):
    try:
        runner = CliRunner(mix_stderr=False)
    except TypeError:
        # Click 8.2+ always captures stderr separately
        runner = CliRunner()
    return runner.invoke(cli, args, **kwargs)


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


@pytest.mark.parametrize(
    "args,stdin",
    (
        (["nb/a.ipynb"], None),
        (["nb"], None),
        ([], "nb/a.ipynb"),
    ),
)
def test_notebook_is_cleared(tmpdir, args, stdin):
    with tmpdir.as_cwd():
        tmpdir.mkdir("nb")
        # json.dumps escapes non-ASCII here; the Output should not
        write("nb/a.ipynb", json.dumps(NOTEBOOK))
        before = tmpdir.join("nb/a.ipynb").read_binary()

        result = invoke(args, input=stdin)

        assert result.exit_code == 0
        assert result.stdout == f"nb/a.ipynb\n---\n{CLEARED}\n\n---\n"
        assert result.stderr == ""
        assert tmpdir.join("nb/a.ipynb").read_binary() == before


def test_notebook_cxml(tmpdir):
    with tmpdir.as_cwd():
        write("a.ipynb", json.dumps(NOTEBOOK))
        result = invoke(["a.ipynb", "--cxml"])
        assert result.exit_code == 0
        assert f"<document_content>\n{CLEARED}\n</document_content>" in result.stdout


def test_notebook_markdown_is_fenced_as_json(tmpdir):
    with tmpdir.as_cwd():
        write("a.ipynb", json.dumps(NOTEBOOK))
        result = invoke(["a.ipynb", "--markdown"])
        assert result.exit_code == 0
        assert result.stdout == f"a.ipynb\n```json\n{CLEARED}\n```\n"


def test_notebook_line_numbers_count_cleared_copy(tmpdir):
    with tmpdir.as_cwd():
        write("a.ipynb", json.dumps(NOTEBOOK))
        result = invoke(["a.ipynb", "--line-numbers"])
        assert result.exit_code == 0
        assert '\n 1  {\n 2   "cells": [\n' in result.stdout
        assert '\n33   "nbformat_minor": 5\n34  }\n' in result.stdout


def test_notebook_without_language_info_gets_empty_metadata(tmpdir):
    notebook = {
        "cells": [],
        "metadata": {"kernelspec": {"name": "python3"}},
        "nbformat": 4,
        "nbformat_minor": 2,
    }
    with tmpdir.as_cwd():
        write("a.ipynb", json.dumps(notebook))
        result = invoke(["a.ipynb"])
        assert result.exit_code == 0
        assert ' "metadata": {},\n' in result.stdout
        assert "kernelspec" not in result.stdout


@pytest.mark.parametrize(
    "text",
    (
        "",
        '<<<<<<< HEAD\n{"cells": []}\n=======\n',
        "[]",
        '{"metadata": {}, "nbformat": 4, "nbformat_minor": 5}',
        '{"cells": {}, "metadata": {}, "nbformat": 4, "nbformat_minor": 5}',
        '{"cells": ["x"], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}',
        '{"cells": [{"source": "x"}], "metadata": {}, "nbformat": 4}',
        '{"cells": [], "metadata": [], "nbformat": 4, "nbformat_minor": 5}',
        '{"cells": [], "metadata": {"language_info": "x"}, "nbformat": 4}',
        '{"worksheets": [{"cells": []}], "metadata": {}, "nbformat": 3}',
        '{"cells": [], "metadata": {}, "nbformat": 3}',
        # A lone surrogate cannot be written out as real Unicode
        '{"cells": [{"cell_type": "raw", "metadata": {}, "source": "\\ud83d"}],'
        ' "metadata": {}, "nbformat": 4, "nbformat_minor": 4}',
        "[" * 200000,
    ),
    ids=lambda text: text[:20],
)
def test_unclearable_notebook_is_included_unchanged_with_warning(tmpdir, text):
    with tmpdir.as_cwd():
        write("bad.ipynb", text)
        write("other.txt", "Contents of other")
        result = invoke(["bad.ipynb", "other.txt"])
        assert result.exit_code == 0
        assert result.stdout.startswith(f"bad.ipynb\n---\n{text}\n\n---\n")
        assert "Contents of other" in result.stdout
        assert (
            "Warning: Including file bad.ipynb without clearing "
            "because it is not a valid nbformat 4 notebook"
        ) in result.stderr
