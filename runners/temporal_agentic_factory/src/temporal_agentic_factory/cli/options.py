"""The helpers that turn command-line option values into what the contracts want,
shared by the submit commands (job, distill, research)."""

import json
from pathlib import Path
from typing import Any

from factory_settings.vault import research_topics_dir

from agentic_factory.job.submission.contract import Schema

ROOT_HELP = (
    "topic folder the entries land in: an absolute path, or a topic name under the "
    "[vault] research_topics setting"
)


def topic_root(value: str) -> str:
    """The topic folder as an absolute path: `~` and relative paths resolved;
    a bare name (`agents`) is a folder under the vault's research_topics."""
    if "/" not in value and not value.startswith("~"):
        return str(research_topics_dir() / value)
    return absolute(value)


def absolute(path: str) -> str:
    """The runner's cwd is not ours, so the job gets an absolute path."""
    return str(Path(path).expanduser().resolve())


def source_url(url: str) -> str:
    """A local path made absolute, since the runner's cwd is not ours; a URL as given."""
    return url if "://" in url else absolute(url)


def tool_list(tools: str | None) -> list[str] | None:
    return [t for t in tools.split(",") if t] if tools is not None else None


def schema(option: str) -> Schema:
    """The `--structured-output` option as a JSON schema: given inline, or as `@file`."""
    text = Path(option[1:]).read_text() if option.startswith("@") else option
    parsed: Schema = json.loads(text)
    return parsed


def given(options: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in options.items() if value is not None}
