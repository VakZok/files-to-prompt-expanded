import json


def clear_notebook(text):
    """
    Return the text of an nbformat 4 notebook with run results, attachments
    and metadata removed, formatted the way Jupyter saves notebooks.

    Raises ValueError if the text is not a notebook that can be cleared.
    """
    try:
        notebook = json.loads(text)
        _clear(notebook)
        cleared = json.dumps(notebook, indent=1, sort_keys=True, ensure_ascii=False)
    except RecursionError:
        raise ValueError("Notebook is nested too deeply")
    # Lone surrogates are legal as JSON escapes but cannot be written as UTF-8.
    # UnicodeEncodeError is a ValueError.
    cleared.encode("utf-8")
    return cleared + "\n"


def _clear(notebook):
    if not isinstance(notebook, dict) or notebook.get("nbformat") != 4:
        raise ValueError("Not an nbformat 4 notebook")

    cells = notebook.get("cells")
    if not isinstance(cells, list):
        raise ValueError("Notebook has no list of cells")
    for cell in cells:
        _clear_cell(cell)

    metadata = notebook.get("metadata", {})
    if not isinstance(metadata, dict):
        raise ValueError("Notebook metadata is not an object")
    language_info = metadata.get("language_info", {})
    if not isinstance(language_info, dict):
        raise ValueError("Notebook language_info is not an object")
    notebook["metadata"] = (
        {"language_info": {"name": language_info["name"]}}
        if "name" in language_info
        else {}
    )


def _clear_cell(cell):
    cell_type = cell.get("cell_type") if isinstance(cell, dict) else None
    if cell_type == "code":
        cell["outputs"] = []
        cell["execution_count"] = None
    elif cell_type in ("markdown", "raw"):
        cell.pop("attachments", None)
    else:
        raise ValueError("Unexpected notebook cell")
    cell["metadata"] = {}
