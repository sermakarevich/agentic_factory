"""The output folder is opened before any model is paid for: made ready and
proved writable when empty, refused (a `ValueError`) when it already holds a
run — one of the run's files, or workers saved in it."""

from pathlib import Path

import pytest

from random_forest.folder import FolderInUse, open_folder
from random_forest.report import ANSWERS, REPORT, RESULT
from random_forest.worker import WORKERS


def test_open_folder_makes_the_folder_and_workers_and_proves_writable(tmp_path: Path) -> None:
    folder = tmp_path / "out"

    open_folder(str(folder))

    assert folder.is_dir()
    assert (folder / WORKERS).is_dir()
    # the proof file is gone again: nothing extra is left behind
    assert list(folder.iterdir()) == [folder / WORKERS]


@pytest.mark.parametrize("name", [ANSWERS, RESULT, REPORT])
def test_open_folder_refuses_a_folder_holding_a_run_file(tmp_path: Path, name: str) -> None:
    folder = tmp_path / "out"
    folder.mkdir()
    (folder / name).write_text("{}", encoding="utf-8")

    with pytest.raises(FolderInUse, match="already holds a run; give another output folder"):
        open_folder(str(folder))
    # and it is a ValueError, so callers may catch it as one
    assert issubclass(FolderInUse, ValueError)


def test_open_folder_refuses_a_folder_with_saved_workers(tmp_path: Path) -> None:
    workers = tmp_path / "out" / WORKERS
    workers.mkdir(parents=True)
    (workers / "tree-alpha-w1-e1.json").write_text("{}", encoding="utf-8")

    with pytest.raises(FolderInUse, match="already holds a run"):
        open_folder(str(tmp_path / "out"))


def test_open_folder_allows_an_empty_workers_folder(tmp_path: Path) -> None:
    # the CLI's own check leaves an empty `workers/`; the workflow's check
    # after it must still pass, and a second opening passes too
    folder = tmp_path / "out"
    (folder / WORKERS).mkdir(parents=True)

    open_folder(str(folder))
    open_folder(str(folder))

    assert (folder / WORKERS).is_dir()


def test_open_folder_fails_when_the_folder_cannot_be_written_to(tmp_path: Path) -> None:
    folder = tmp_path / "out"
    (folder / WORKERS).mkdir(parents=True)
    folder.chmod(0o555)
    try:
        with pytest.raises(PermissionError):
            open_folder(str(folder))
    finally:
        folder.chmod(0o755)
