"""Dung diagramio_benchmark.ipynb tu tools/notebook_src.txt + harness/*.py.

  python tools/build_notebook.py

notebook_src.txt chia o bang cac dong danh dau:
  #%% md                 -> o markdown
  #%% code               -> o code
  #%% writefile <file>   -> o code '%%writefile /kaggle/working/bench/harness/<file>' + noi dung harness/<file>
Sua harness thi sua file .py trong harness/ (chay duoc selftest tai may), roi chay lai script nay.
"""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "tools" / "notebook_src.txt"
OUT = ROOT / "diagramio_benchmark.ipynb"
HARNESS_DIR = "/kaggle/working/bench/harness"


def lines(text):
    text = text.strip("\n")
    parts = text.split("\n")
    return [p + "\n" for p in parts[:-1]] + [parts[-1]] if parts else []


def build():
    cells, kind, buf = [], None, []

    def flush():
        if kind is None:
            return
        body = "\n".join(buf).strip("\n")
        if kind == "md":
            cells.append({"cell_type": "markdown", "metadata": {}, "source": lines(body)})
        elif kind == "code":
            cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": lines(body)})
        else:
            name = kind.split(" ", 1)[1].strip()
            code = (ROOT / "harness" / name).read_text().rstrip("\n")
            cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
                          "source": lines(f"%%writefile {HARNESS_DIR}/{name}\n{code}")})

    for line in SRC.read_text().splitlines():
        if line.startswith("#%% "):
            flush()
            kind, buf = line[4:].strip(), []
        else:
            buf.append(line)
    flush()
    nb = {"cells": cells, "nbformat": 4, "nbformat_minor": 4,
          "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                       "language_info": {"name": "python"}}}
    OUT.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n")
    print(f"{OUT} : {len(cells)} o ({sum(c['cell_type'] == 'code' for c in cells)} code)")


if __name__ == "__main__":
    build()
