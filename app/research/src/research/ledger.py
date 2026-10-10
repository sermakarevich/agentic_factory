"""The sources ledger (`sources.md`): every candidate the run considered,
one row each, in the knowledge-base recipe's eight columns. Built by code
so the table always renders and every folder is a link that resolves."""

import re
from pathlib import Path

from factory_settings import vault

from research.contract import Candidate, SourceStatus, Status
from research.run import Research

HEADER = "| # | status | kind | score | source | sub-topic | folder | origin |"
SEPARATOR = "|---|---|---|---|---|---|---|---|"
UP_FROM_RUN = "../.."
_URL_IN_ROW = re.compile(r"\]\((\S+)\)")


def ledger(research: Research) -> str:
    """The whole ledger for the run folder (`<root>/research/<date>/sources.md`)."""
    rows = [_row(n, item, research) for n, item in enumerate(research.candidates, start=1)]
    return "\n".join([HEADER, SEPARATOR, *rows])


def merged(existing: str, fresh: str) -> str:
    """An earlier ledger with this run's rows added: a row whose url this run
    considered again is replaced, every other row is kept, all renumbered."""
    new_rows = _rows(fresh)
    new_urls = {_url(row) for row in new_rows}
    kept = [row for row in _rows(existing) if _url(row) not in new_urls]
    numbered = [_renumbered(n, row) for n, row in enumerate([*kept, *new_rows], start=1)]
    return "\n".join([HEADER, SEPARATOR, *numbered]) + "\n"


def entry_link(path: str, root: str, up: str) -> str:
    """A wiki link to the summary of the entry at `path` from a file `up`
    below the topic folder: `[[../../<Name>/summary]]` for one under the
    root, vault-relative for one elsewhere in the vault, the path as text
    when it is outside both."""
    folder = Path(path)
    if folder.is_relative_to(root):
        return f"[[{up}/{folder.relative_to(root)}/summary]]"
    if folder.is_relative_to(vault.workdir()):
        return f"[[{folder.relative_to(vault.workdir())}/summary]]"
    return path


def origin_link(origin: str) -> str:
    """A vault-relative wiki link to the summary of an entry already in the
    knowledge base, from its folder relative to the knowledge folder."""
    knowledge = vault.research_dir().parent
    if not knowledge.is_relative_to(vault.workdir()):
        return origin
    return f"[[{knowledge.relative_to(vault.workdir())}/{origin}/summary]]"


def _row(number: int, item: Candidate, research: Research) -> str:
    status, folder, origin = _place(item, research)
    kind = item.scores.kind if item.scores else item.kind
    score = f"{item.scores.relevance:g}" if item.scores else ""
    source = f"[{_cell(item.title)}]({item.url})"
    subtopic = research.subtopic_of(item.url)
    return (
        f"| {number} | {status} | {kind} | {score} | {source} | {subtopic} | {folder} | {origin} |"
    )


def _place(item: Candidate, research: Research) -> tuple[str, str, str]:
    """The recipe's status with the folder or origin cell that backs it."""
    if item.status == Status.in_kb:
        return "in_kb", "", origin_link(item.origin)
    if item.status != Status.shortlist:
        return item.status.value, "", ""
    outcome = research.outcome_of(item.url)
    if outcome is None:
        return "unreachable", "no distill run", ""
    if outcome.status == SourceStatus.succeeded:
        return "processed", entry_link(outcome.path, research.request.root, UP_FROM_RUN), ""
    return "unreachable", _cell(outcome.reason), ""


def _cell(text: str) -> str:
    """Text safe inside a table cell: one line, pipes escaped."""
    return " ".join(text.split()).replace("|", "\\|")


def _rows(text: str) -> list[str]:
    """The data rows of a ledger: table lines that are not its header or separator."""
    lines = [line.rstrip() for line in text.splitlines()]
    return [line for line in lines if line.startswith("| ") and line not in (HEADER, SEPARATOR)]


def _url(row: str) -> str:
    found = _URL_IN_ROW.search(row)
    return found.group(1) if found else row


def _renumbered(number: int, row: str) -> str:
    _, _, rest = row.partition("|")
    _, _, rest = rest.partition("|")
    return f"| {number} |{rest}"
