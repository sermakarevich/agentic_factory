"""The `write_article` command: its help, submit and detach, the sketch
from an argument or a file, and the request built from its options."""

from pathlib import Path
from typing import Any

from article.contract import ArticleRequest
from article.settings.load import settings as article_settings
from typer.testing import CliRunner

from temporal_agentic_factory.cli import article as cli
from temporal_agentic_factory.cli.app import app
from temporal_agentic_factory.workflows.job import search_attributes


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


def _request(client: FakeClient) -> ArticleRequest:
    assert isinstance(client.args[1], ArticleRequest)
    return client.args[1]


def test_help_names_every_option() -> None:
    result = CliRunner().invoke(app, ["run", "write_article", "--help"])

    assert result.exit_code == 0
    for option in ("--sketch-file", "--name", "--topic", "--media", "--detach"):
        assert option in result.output


def test_detach_prints_the_workflow_id(monkeypatch: Any) -> None:
    client = _client(monkeypatch)

    result = CliRunner().invoke(app, ["run", "write_article", "Agent evals", "--detach"])

    assert result.exit_code == 0
    assert client.kwargs["id"].startswith("article-agent-evals-")
    assert client.kwargs["id"] in result.output
    assert client.kwargs["static_summary"] == "Agent evals"
    assert client.kwargs["search_attributes"].get(search_attributes.NAME) == "Agent evals"


def test_options_left_out_keep_the_settings_defaults(monkeypatch: Any) -> None:
    client = _client(monkeypatch)

    CliRunner().invoke(app, ["run", "write_article", "Agent evals", "--detach"])

    request = _request(client)
    assert (request.name, request.topic) == ("", "")
    assert request.structurer.model == article_settings.structurer.model
    assert request.linker.provider == article_settings.linker.provider


def test_the_sketch_is_read_from_a_file_and_named_by_its_first_line(
    monkeypatch: Any, tmp_path: Path
) -> None:
    client = _client(monkeypatch)
    sketch = tmp_path / "sketch.md"
    sketch.write_text("\n# Agent memory\n- recall\n", encoding="utf-8")

    result = CliRunner().invoke(
        app,
        [
            "run",
            "write_article",
            "--sketch-file",
            str(sketch),
            "--writer-model",
            "sonnet",
            "--detach",
        ],
    )

    assert result.exit_code == 0
    request = _request(client)
    assert request.sketch == "\n# Agent memory\n- recall\n"
    assert request.writer.model == "sonnet"
    assert client.kwargs["static_summary"] == "Agent memory"


def test_neither_or_both_sketches_are_refused(monkeypatch: Any, tmp_path: Path) -> None:
    _client(monkeypatch)
    sketch = tmp_path / "sketch.md"
    sketch.write_text("x", encoding="utf-8")

    for args in ([], ["x", "--sketch-file", str(sketch)]):
        result = CliRunner().invoke(app, ["run", "write_article", *args, "--detach"])
        assert result.exit_code != 0
