"""The `decision_tree` command: its help, submit and detach, and the request
built from its options."""

from pathlib import Path
from typing import Any

from decision_tree.contract import DecisionTreeRequest
from decision_tree.settings.load import settings as dt_settings
from typer.testing import CliRunner

from temporal_agentic_factory.cli import decision_tree as cli
from temporal_agentic_factory.cli.app import app


class FakeHandle:
    """Stands in for a workflow handle: only its id is read."""

    def __init__(self, id: str) -> None:
        self.id = id


class FakeClient:
    """Records the start call; stands in for the Temporal client."""

    def __init__(self) -> None:
        self.args: tuple[Any, ...] = ()
        self.kwargs: dict[str, Any] = {}

    async def start_workflow(self, *args: Any, **kwargs: Any) -> FakeHandle:
        self.args = args
        self.kwargs = kwargs
        return FakeHandle(str(kwargs.get("id")))


def _client(monkeypatch: Any) -> FakeClient:
    """The cli's `connect` returning the fake, recording the start."""
    fake = FakeClient()

    async def fake_connect() -> FakeClient:
        return fake

    monkeypatch.setattr(cli, "connect", fake_connect)
    monkeypatch.setattr(cli, "refuse_unconfigured", lambda *providers: None)
    return fake


def _request(client: FakeClient) -> DecisionTreeRequest:
    assert isinstance(client.args[1], DecisionTreeRequest)
    return client.args[1]


def _invoke(*options: str) -> Any:
    return CliRunner().invoke(app, ["run", "decision_tree", "--detach", *options])


def test_help_names_every_option() -> None:
    result = CliRunner().invoke(app, ["run", "decision_tree", "--help"])

    assert result.exit_code == 0
    for option in (
        "--prompt-file",
        "--models",
        "--variations",
        "--executions",
        "--workdir",
        "--output-dir",
        "--rare-share",
        "--detach",
        "--workflow-id",
    ):
        assert option in result.output


def test_af_run_lists_decision_tree() -> None:
    assert "decision_tree" in CliRunner().invoke(app, ["run", "--help"]).output


def test_detach_prints_the_workflow_id_and_keeps_the_settings_defaults(
    monkeypatch: Any, tmp_path: Path
) -> None:
    client = _client(monkeypatch)

    result = _invoke("Find the bugs", "--workdir", str(tmp_path))

    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == client.kwargs["id"]
    assert client.kwargs["id"].startswith("decision-tree-find-the-bugs-")
    request = _request(client)
    assert request.prompt == "Find the bugs"
    assert request.workdir == str(tmp_path.resolve())
    assert [model.name for model in request.models] == dt_settings.decision_tree.models
    assert (request.variations, request.executions, request.rare_share) == (
        dt_settings.decision_tree.variations,
        dt_settings.decision_tree.executions,
        dt_settings.decision_tree.rare_share,
    )
    assert request.output_dir.endswith(client.kwargs["id"])


def test_models_are_comma_separated_and_options_are_applied(
    monkeypatch: Any, tmp_path: Path
) -> None:
    client = _client(monkeypatch)
    (tmp_path / "work").mkdir()

    result = _invoke(
        "Find the bugs\nin the parser",
        "--models",
        "claude:alpha, opencode:beta",
        "--variations",
        "2",
        "--executions",
        "3",
        "--rare-share",
        "0.5",
        "--workdir",
        str(tmp_path / "work"),
        "--output-dir",
        str(tmp_path / "out"),
    )

    assert result.exit_code == 0, result.output
    request = _request(client)
    assert [(model.provider, model.name) for model in request.models] == [
        ("claude", "alpha"),
        ("opencode", "beta"),
    ]
    assert (request.variations, request.executions, request.rare_share) == (2, 3, 0.5)
    assert request.output_dir == str((tmp_path / "out").resolve())


def test_a_prompt_file_is_read_and_a_relative_workdir_is_made_absolute(
    monkeypatch: Any, tmp_path: Path
) -> None:
    client = _client(monkeypatch)
    (tmp_path / "task.md").write_text("Find the bugs\ncarefully\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    result = _invoke("--prompt-file", "task.md", "--workdir", ".")

    assert result.exit_code == 0, result.output
    request = _request(client)
    assert request.prompt == "Find the bugs\ncarefully\n"
    assert request.workdir == str(tmp_path.resolve())
    assert client.kwargs["id"].startswith("decision-tree-find-the-bugs-")


def test_prompt_and_prompt_file_together_are_refused(monkeypatch: Any, tmp_path: Path) -> None:
    _client(monkeypatch)
    (tmp_path / "task.md").write_text("Find the bugs\n")

    result = _invoke("Find the bugs", "--prompt-file", str(tmp_path / "task.md"))

    assert result.exit_code != 0
    assert "not both" in result.output


def test_no_prompt_at_all_is_refused(monkeypatch: Any, tmp_path: Path) -> None:
    _client(monkeypatch)

    result = _invoke("--workdir", str(tmp_path))

    assert result.exit_code != 0
    assert "one of them" in result.output


def test_a_missing_workdir_is_refused(monkeypatch: Any, tmp_path: Path) -> None:
    _client(monkeypatch)

    result = _invoke("Find the bugs", "--workdir", str(tmp_path / "missing"))

    assert result.exit_code == 1
    assert "does not exist" in result.output


def test_an_output_dir_inside_the_workdir_is_refused_cleanly(
    monkeypatch: Any, tmp_path: Path
) -> None:
    _client(monkeypatch)

    result = _invoke(
        "Find the bugs",
        "--workdir",
        str(tmp_path),
        "--output-dir",
        str(tmp_path / "out"),
    )

    assert result.exit_code == 1
    assert "output_dir" in result.output and "inside workdir" in result.output
    assert "Traceback" not in result.output


def test_an_invalid_request_is_refused_with_one_clean_line(
    monkeypatch: Any, tmp_path: Path
) -> None:
    _client(monkeypatch)

    result = _invoke("Find the bugs", "--workdir", str(tmp_path), "--variations", "0")

    assert result.exit_code == 1
    assert "variations must be at least 1" in result.output
    assert "Value error" not in result.output
    assert "Traceback" not in result.output
    assert result.output.count("af: error:") == 1


def test_the_default_output_dir_ends_with_the_workflow_id(monkeypatch: Any, tmp_path: Path) -> None:
    client = _client(monkeypatch)

    result = _invoke("Find the bugs", "--workdir", str(tmp_path), "--workflow-id", "dt-fixed")

    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == "dt-fixed"
    request = _request(client)
    assert request.output_dir.endswith("dt-fixed")
    assert (
        dt_settings.decision_tree.output_root.strip("~") in request.output_dir
        or "decision_tree" in request.output_dir
    )
