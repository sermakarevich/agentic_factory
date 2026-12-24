"""Every random_forest prompt: one template per job, one function per job
collecting the variables that job is given."""

from collections.abc import Sequence
from pathlib import Path
from string import Template

from random_forest.contract import MergedItem, RandomForestRequest
from random_forest.forest import Forest

FOLDER = Path(__file__).parent


def rephrase_prompt(request: RandomForestRequest) -> str:
    """The rephraser's prompt: the author's task and how many other wordings
    to rewrite it in (variations minus the author's own wording)."""
    return _rendered("rephrase", {"count": request.variations - 1, "prompt": request.prompt})


def tree_prompt(wording: str) -> str:
    """One tree's prompt: one wording of the task, worked on alone."""
    return _rendered("tree", {"wording": wording})


def merge_prompt(forest: Forest, problems: Sequence[str]) -> str:
    """The merger's prompt: the task, the findings as `[f1] title | where |
    detail`, and the problems of the previous try (nothing on the first)."""
    return _rendered(
        "merge",
        {
            "task": forest.request.prompt,
            "findings": _findings(forest),
            "problems": "\n".join(f"- {problem}" for problem in problems),
        },
    )


def check_prompt(
    forest: Forest,
    rare_items: Sequence[MergedItem] | None = None,
    earlier_rare_items: Sequence[MergedItem] = (),
) -> str:
    """One checker's prompt: the task, the rare items in this batch with
    their counts (never which model returned them), and the common items
    plus any earlier batches' rare items for duplicate context."""
    target = forest.rare_items if rare_items is None else list(rare_items)
    context = [*forest.common_items, *earlier_rare_items]
    return _rendered(
        "check",
        {
            "task": forest.request.prompt,
            "rare_items": _rare_items(target, forest),
            "common_items": _context_items(context),
        },
    )


def _findings(forest: Forest) -> str:
    """The findings for the merger, one per line as `[f1] title | where |
    detail`; `(none)` when there are none."""
    lines = [
        f"[{finding.id}] {_one_line(finding.item.title)} | {_one_line(finding.item.where)} | "
        f"{_one_line(finding.item.detail)}"
        for finding in forest.findings
    ]
    return "\n".join(lines) or "(none)"


def _rare_items(items: Sequence[MergedItem], forest: Forest) -> str:
    """The rare items for a checker: id, title, where it is, its detail and
    how many of the answered trees returned it; `(none)` when there are none."""
    blocks = [_rare_item(item, forest) for item in items]
    return "\n\n".join(blocks) or "(none)"


def _rare_item(item: MergedItem, forest: Forest) -> str:
    """One rare item for a checker, with no word on which model returned it:
    its own where and detail first, then every differing version the trees
    gave as `also reported as:` lines."""
    shown = f"{item.where}\n  {item.detail}"
    also = _also_reported(item, forest)
    if also:
        shown += f"\n  also reported as:\n{also}"
    return (
        f"- [{item.id}] {item.title} (returned by {item.trees} of "
        f"{forest.answered_trees} trees)\n"
        f"  where: {shown}"
    )


def _also_reported(item: MergedItem, forest: Forest) -> str:
    """The item's other versions, one `where | detail` line per differing
    (where, detail) among its member findings — never which model returned
    any of them. Empty when every member says what is already shown."""
    by_id = {finding.id: finding for finding in forest.findings}
    seen = {(item.where, item.detail)}
    lines: list[str] = []
    for member in item.members:
        finding = by_id.get(member)
        if finding is None:
            continue
        version = (finding.item.where, finding.item.detail)
        if version in seen:
            continue
        seen.add(version)
        lines.append(f"  - {_one_line(version[0])} | {_one_line(version[1])}")
    return "\n".join(lines)


def _context_items(items: Sequence[MergedItem]) -> str:
    """The common and earlier rare items for a checker judging duplicates,
    one line each as `- [I03] title (where)`; `(none)` when there are none."""
    lines = [_common_item(item) for item in items]
    return "\n".join(lines) or "(none)"


def _common_item(item: MergedItem) -> str:
    """One common item on one line: its id and title, and its where in
    brackets when it has one."""
    line = f"- [{item.id}] {_one_line(item.title)}"
    if item.where:
        line += f" ({_one_line(item.where)})"
    return line


def _one_line(text: str) -> str:
    """A text on one line: line breaks as spaces, so a finding stays one line."""
    return text.replace("\r", " ").replace("\n", " ")


def _rendered(name: str, values: dict[str, object]) -> str:
    """The template `name.md` in this folder with `values` filled in. Values
    are never re-parsed, so a `$` in the task (or a wording) is safe."""
    text = (FOLDER / f"{name}.md").read_text(encoding="utf-8")
    return Template(text).substitute(values)
