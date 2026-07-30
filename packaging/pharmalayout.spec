# PyInstaller build description for the Windows executable.
#
# A spec file rather than a long command line, because three of the decisions
# below need a reason written next to them and a command line has nowhere to
# put one.
#
# Built by .github/workflows/windows-exe.yml on a Windows runner. It cannot be
# built on macOS or Linux for Windows: PyInstaller freezes the interpreter and
# the binary extensions of the machine it runs on, so the only way to get a
# .exe is to run it on Windows.

from PyInstaller.utils.hooks import collect_data_files

# Everything the package reads through `importlib.resources` at run time: the
# page, the two typeface weights and their licence, the lookup table, the
# schema, the assumption ledger and the sharing policy packs. None of them is
# imported, so nothing would pull them in on its own -- and the failure is not
# subtle. Without the packs the loader has no configuration at all; without
# `web/index.html` the page is a blank response.
datas = collect_data_files("pharma_layout", excludes=["**/__pycache__", "**/*.py"])

hiddenimports = [
    # pandas loads its Excel reader lazily by name, so the dependency graph
    # never sees it and the frozen build reads no workbook at all.
    "openpyxl",
    "pandas.io.excel._openpyxl",
]

excludes = [
    # Nothing in the package imports these; they arrive as transitive weight.
    # matplotlib alone is 24 MB of a build a person waits to download.
    "matplotlib",
    "tkinter",
    "PyQt5",
    "PySide2",
    "pytest",
    "hypothesis",
    "mypy",
    "IPython",
    "notebook",
]

analysis = Analysis(
    ["entry.py"],
    pathex=["src"],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(analysis.pure)

executable = EXE(
    pyz,
    analysis.scripts,
    exclude_binaries=True,
    name="PharmaLayout",
    console=True,
    # The window is the program. `START HERE.md` tells the reader to leave it
    # open and ignore it, and it is where a refusal -- a workbook that stacks
    # equipment options, a missing field -- is printed in full.
    disable_windowed_traceback=False,
    upx=False,
)

# One directory, not one file. `--onefile` unpacks the whole bundle to a temp
# directory on *every* launch, and this bundle is scipy and numpy: that is a
# ten-to-twenty-second pause, every time, before anything appears. A folder
# with one obvious PharmaLayout.exe in it starts immediately and is what the
# workflow zips.
COLLECT(
    executable,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    name="PharmaLayout",
)
