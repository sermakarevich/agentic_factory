"""One worker's record as files: `workers/<name>.json` with everything,
nothing cut, and the same name `.md` for a human. A worker is every model
call of a run (the rephraser, each tree, each merge attempt, each checker);
`save_worker` makes the folder and writes both files."""

import json
import re
from pathlib import Path
from typing import Any

from random_forest.contract import Spend, WorkerRecord

WORKERS = "workers"  # the folder of the workers' records, in the output folder


def worker_filename(record: WorkerRecord) -> str:
    """The file name stem of a record: its name with every `/` as `-`
    (`tree/alpha/w1/e1` is `tree-alpha-w1-e1`)."""
    return record.name.replace("/", "-")


def save_worker(output_dir: str, record: WorkerRecord) -> str:
    """Both of the worker's files under `<output_dir>/workers/` (made if
    needed): the json with the full record, then the markdown; the json path.
    Saved as soon as the worker ends, so a later failure loses nothing."""
    folder = Path(output_dir) / WORKERS
    folder.mkdir(parents=True, exist_ok=True)
    filename = worker_filename(record)
    json_path = folder / f"{filename}.json"
    json_path.write_text(
        json.dumps(record.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (folder / f"{filename}.md").write_text(worker_md(record), encoding="utf-8")
    return str(json_path)


def worker_md(record: WorkerRecord) -> str:
    """The worker for a human: its name, model, status, session id, duration
    and spend, then its output, its own report (left out when it has none),
    and last its prompt exactly as built (af adds the submission
    instructions after it when a coder runs)."""
    parts = [_header(record), f"## Output\n\n{_output_body(record.output)}"]
    report = _report_section(record.report)
    if report is not None:
        parts.append(report)
    parts.append(_prompt_section(record.prompt))
    return "\n\n".join(parts) + "\n"


def _header(record: WorkerRecord) -> str:
    """The title and the one line each for model, status (`ok`, or the
    failure), session id, duration and spend."""
    duration = f"{record.duration_sec:g} sec" if record.duration_sec is not None else "(unknown)"
    lines = [
        f"# {record.name}",
        f"- model: {record.provider}:{record.model}",
        f"- status: {record.failure or 'ok'}",
        f"- session id: {record.session_id or '(unknown)'}",
        f"- duration: {duration}",
        f"- spend: {_spend_line(record.spend)}",
    ]
    return "\n".join(lines)


def _output_body(output: dict[str, Any] | None) -> str:
    """The output as markdown: items as headings, votes, wordings and groups
    as lists, anything else as a json block; `(none)` when there is none.
    A shape that does not fit any of those still renders, so a raw output
    that did not validate is kept whole."""
    if output is None:
        return "(none)"
    if isinstance(output.get("items"), list):
        return _items_body(output["items"])
    if isinstance(output.get("votes"), list):
        return _votes_body(output["votes"])
    if isinstance(output.get("wordings"), list):
        return _wordings_body(output["wordings"])
    if isinstance(output.get("groups"), list):
        return _groups_body(output["groups"])
    return _json_body(output)


def _items_body(items: list[Any]) -> str:
    """The items, each as a heading with its detail and where it was found."""
    blocks = [_item_block(item) for item in items]
    return "\n\n".join(blocks) if blocks else "(none)"


def _item_block(item: Any) -> str:
    """One item: its title as a heading, its detail, and its importance and
    where, when present."""
    if not isinstance(item, dict):
        return _json_body(item)
    parts = [f"### {item.get('title') or '(untitled)'}"]
    if item.get("detail"):
        parts.append(str(item["detail"]))
    meta = []
    if item.get("importance"):
        meta.append(f"- importance: {item['importance']}")
    if item.get("where"):
        meta.append(f"- where: {item['where']}")
    if meta:
        parts.append("\n".join(meta))
    return "\n\n".join(parts)


def _votes_body(votes: list[Any]) -> str:
    """The votes as a list: the item, keep or drop, why, importance and reason."""
    lines = [_vote_line(vote) for vote in votes]
    return "\n".join(lines) if lines else "(none)"


def _vote_line(vote: Any) -> str:
    """One vote: its item, keep or drop, its why (and importance when kept
    and stated) and its reason, as given."""
    if not isinstance(vote, dict):
        return f"- {_as_text(vote)}"
    keep = bool(vote.get("keep"))
    line = f"- {vote.get('item') or '(unknown item)'}: {'keep' if keep else 'drop'}"
    importance = vote.get("importance") if keep else None
    tags = [str(part) for part in (vote.get("why"), importance) if part]
    if tags:
        line += f" ({', '.join(tags)})"
    if vote.get("reason"):
        line += f": {vote['reason']}"
    return line


def _wordings_body(wordings: list[Any]) -> str:
    """The wordings as a list, one per line."""
    lines = [f"- {wording}" for wording in wordings]
    return "\n".join(lines) if lines else "(none)"


def _groups_body(groups: list[Any]) -> str:
    """The groups as a list: each group's title and its finding ids."""
    lines = [_group_line(group) for group in groups]
    return "\n".join(lines) if lines else "(none)"


def _group_line(group: Any) -> str:
    """One group: its title, then the finding ids that mean the same thing."""
    if not isinstance(group, dict):
        return f"- {_as_text(group)}"
    title = group.get("title") or "(untitled)"
    members = group.get("members")
    if isinstance(members, list) and members:
        return f"- {title}: {', '.join(str(member) for member in members)}"
    return f"- {title}"


def _json_body(value: Any) -> str:
    """Anything else as a json block, fenced longer than any backtick run in it."""
    text = json.dumps(value, indent=2, ensure_ascii=False)
    fence = _fence_for(text)
    return f"{fence}json\n{text}\n{fence}"


def _report_section(report: dict[str, Any] | None) -> str | None:
    """The worker's own report: its task and verdict, then what it did, what
    it did not do and its problems, each as it stated them. None when the
    worker has no report (an llm call)."""
    if report is None:
        return None
    parts = ["## Worker's own report"]
    lines = []
    if report.get("task"):
        lines.append(f"- task: {report['task']}")
    if report.get("verdict"):
        lines.append(f"- verdict: {report['verdict']}")
    if lines:
        parts.append("\n".join(lines))
    for heading, key in (("Done", "done"), ("Not done", "not_done"), ("Problems", "problems")):
        if key in report:
            parts.append(f"### {heading}\n\n{_list_body(report[key])}")
    return "\n\n".join(parts)


def _list_body(value: Any) -> str:
    """A report field as a list, one item per line; `(none)` when empty."""
    if isinstance(value, list):
        lines = [f"- {item}" for item in value]
        return "\n".join(lines) if lines else "(none)"
    return str(value)


def _prompt_section(prompt: str) -> str:
    """The prompt last, exactly as this workflow built it (af adds the
    submission instructions after it when a coder runs; what is saved here
    does not change), in a fenced block whose fence is longer than any run
    of backticks inside the prompt, so nothing in it ends the block."""
    fence = _fence_for(prompt)
    return f"## Prompt\n\n{fence}\n{prompt}\n{fence}"


def _fence_for(text: str) -> str:
    """A backtick fence longer than any run of backticks in `text` (at least 3)."""
    longest = max((len(match.group(0)) for match in re.finditer(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def _spend_line(spend: Spend) -> str:
    """One spend as one line: cost, tokens (cache reads and writes among
    them), jobs and unknowns."""
    return (
        f"cost_usd={spend.cost_usd:g}, input_tokens={spend.input_tokens}, "
        f"output_tokens={spend.output_tokens}, cache_read_tokens={spend.cache_read_tokens}, "
        f"cache_write_tokens={spend.cache_write_tokens}, jobs={spend.jobs}, "
        f"unknown={spend.unknown}"
    )


def _as_text(value: Any) -> str:
    """A value that is not a dict as one line: its json when it has one."""
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)
