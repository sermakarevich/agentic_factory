"""Opening the output folder of one run: a folder that already holds a run
is refused before any model is paid for, an empty one is made ready and
proved writable. The CLI calls `open_folder` before it starts the workflow
and the workflow's first activity calls it again."""

import os
import tempfile
from pathlib import Path

from random_forest.report import ANSWERS, REPORT, RESULT
from random_forest.worker import WORKERS

RUN_FILES = (ANSWERS, RESULT, REPORT)  # the files whose presence means a run already landed here


class FolderInUse(ValueError):
    """The output folder already holds a run, so this one may not land there."""


def open_folder(output_dir: str) -> None:
    """Make `output_dir` and its `workers/` folder ready for one run, and
    prove the folder can be written to (a temporary file, removed again).
    Refuses, with `FolderInUse`, a folder that already holds a run: an
    `answers.json`, `result.json` or `report.md`, or a `workers/` that is
    not empty. An empty `workers/` — the CLI's own check left one — passes,
    so the workflow's check after it passes too."""
    folder = Path(output_dir)
    _refuse_folder_holding_a_run(folder)
    (folder / WORKERS).mkdir(parents=True, exist_ok=True)
    _prove_writable(folder)


def _refuse_folder_holding_a_run(folder: Path) -> None:
    """`FolderInUse` when the folder holds a run's files or saved workers."""
    if any((folder / name).exists() for name in RUN_FILES):
        raise FolderInUse(f"{folder} already holds a run; give another output folder")
    workers = folder / WORKERS
    if workers.is_dir() and any(workers.iterdir()):
        raise FolderInUse(f"{folder} already holds a run; give another output folder")


def _prove_writable(folder: Path) -> None:
    """A temporary file in the folder, made and removed again: proof the
    run's files will land there, before any model is paid for."""
    handle, name = tempfile.mkstemp(dir=folder, prefix=".open-check-")
    os.close(handle)
    Path(name).unlink()
