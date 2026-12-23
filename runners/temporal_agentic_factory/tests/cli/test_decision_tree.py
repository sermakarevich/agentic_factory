"""The `decision_tree` command: its help, submit and detach, and the request
built from its options."""

from pathlib import Path
from typing import Any

from decision_tree.contract import DecisionTreeRequest
from decision_tree.settings.load import settings as dt_settings
from typer.testing import CliRunner

from temporal_agentic_factory.cli import decision_tree as cli
from temporal_agentic_factory.cli.app import app
from temporal_agentic_factory.cli.errors import normalize_workflow_type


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


def test_an_empty_models_option_keeps_the_settings_models(monkeypatch: Any, tmp_path: Path) -> None:
    client = _client(monkeypatch)

    result = _invoke("Find the bugs", "--models", "", "--workdir", str(tmp_path))

    assert result.exit_code == 0, result.output
    assert [model.name for model in _request(client).models] == dt_settings.decision_tree.models


def test_a_models_option_of_only_commas_and_blanks_keeps_the_settings_models(
    monkeypatch: Any, tmp_path: Path
) -> None:
    client = _client(monkeypatch)

    result = _invoke("Find the bugs", "--models", " , ,", "--workdir", str(tmp_path))

    assert result.exit_code == 0, result.output
    assert [model.name for model in _request(client).models] == dt_settings.decision_tree.models


def test_an_unknown_merger_llm_provider_is_refused_cleanly(
    monkeypatch: Any, tmp_path: Path
) -> None:
    client = _client(monkeypatch)
    monkeypatch.setattr(dt_settings.merger, "provider", "bogus-llm")

    result = _invoke("Find the bugs", "--workdir", str(tmp_path))

    assert result.exit_code == 1
    assert "llm provider 'bogus-llm' for the merger is not known" in result.output
    assert "Traceback" not in result.output
    assert client.args == ()


def test_an_unknown_rephraser_llm_provider_is_refused_only_with_more_wordings(
    monkeypatch: Any, tmp_path: Path
) -> None:
    _client(monkeypatch)
    monkeypatch.setattr(dt_settings.rephraser, "provider", "bogus-llm")

    one_wording = _invoke("Find the bugs", "--variations", "1", "--workdir", str(tmp_path))
    assert one_wording.exit_code == 0, one_wording.output

    many_wordings = _invoke("Find the bugs", "--variations", "2", "--workdir", str(tmp_path))
    assert many_wordings.exit_code == 1
    assert "llm provider 'bogus-llm' for the rephraser is not known" in many_wordings.output


def test_the_workflow_id_help_says_it_names_the_default_output_folder() -> None:
    result = CliRunner().invoke(app, ["run", "decision_tree", "--help"])
    text = " ".join(result.output.split())

    assert result.exit_code == 0
    assert "also names the default output folder" in text
    assert "used before is refused (its folder holds that run)" in text


def test_an_output_folder_holding_a_run_is_refused_before_anything_starts(
    monkeypatch: Any, tmp_path: Path
) -> None:
    client = _client(monkeypatch)
    work = tmp_path / "work"
    work.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    (out / "result.json").write_text("{}", encoding="utf-8")

    result = _invoke("Find the bugs", "--workdir", str(work), "--output-dir", str(out))

    assert result.exit_code == 1
    assert "already holds a run; give another output folder" in result.output
    assert "Traceback" not in result.output
    assert client.args == ()


def test_decision_tree_is_a_workflow_type() -> None:
    assert normalize_workflow_type("decision_tree") == "decision_tree"
    assert normalize_workflow_type("Decision_Tree") == "decision_tree"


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
