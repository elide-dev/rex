"""Start a clean Vim split with snapshot signs. No project text enters Ex commands."""

from pathlib import Path
import shutil
import subprocess
import tempfile

from inspector import Document
from project import source

STYLE = """
set number signcolumn=yes cursorline nomodeline noexrc
syntax enable
if expand('%:e') ==# 'pkl'
  syntax keyword pklKeyword amends extends import module local hidden class new function if else when for in let true false null
  syntax match pklComment "//.*$"
  syntax region pklString start=+"+ skip=+\\\\.+ end=+"+
  highlight default link pklKeyword Keyword
  highlight default link pklComment Comment
  highlight default link pklString String
endif
sign define Hit text=+ texthl=MoreMsg
sign define Miss text=- texthl=ErrorMsg
sign define Partial text=~ texthl=WarningMsg
sign define Finding text=! texthl=ErrorMsg
augroup ElideSnapshot
  autocmd!
  autocmd TextChanged,TextChangedI,BufReadPost <buffer> call sign_unplace('Elide', {'buffer':bufnr()})
augroup END
"""


def script(doc, line, column):
    yield STYLE
    symbols = {"+": "Hit", "-": "Miss", "~": "Partial"}
    for idx, n in enumerate(sorted(doc.marks.keys() | doc.findings.keys()), 1):
        if n <= len(doc.lines):
            mark = "Finding" if n in doc.findings else symbols[doc.marks[n][0]]
            yield f"call sign_place({idx}, 'Elide', '{mark}', bufnr(), {{'lnum':{n}}})"
    yield f"call cursor({max(1, int(line))},{max(1, int(column))})"


def edit(root, args):
    if not 1 <= len(args) <= 3:
        raise ValueError("Expected edit FILE [LINE [COLUMN]]")
    vim = shutil.which("vim") or shutil.which("nvim")
    if not vim:
        raise ValueError("Install Vim or Neovim, or use elide-rex source FILE")
    path = Path(source(root, args[0]))
    doc = Document.load(root, path)
    with tempfile.TemporaryDirectory() as directory:
        startup = Path(directory) / "elide.vim"
        startup.write_text("\n".join(script(doc, *(args[1:] + [1, 1])[:2])) + "\n")
        return subprocess.call(
            [
                vim,
                "-u",
                "NONE",
                "-i",
                "NONE",
                "--cmd",
                "set nomodeline noexrc",
                "-S",
                str(startup),
                "--",
                str(path),
            ],
            cwd=root,
        )
