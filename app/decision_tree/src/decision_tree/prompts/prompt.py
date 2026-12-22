"""Every decision_tree prompt: one template per job, one function per job
collecting the variables that job is given."""

from collections.abc import Sequence
from pathlib import Path
from string import Template

from decision_tree.contract import DecisionTreeRequest, MergedItem
from decision_tree.forest import Forest

FOLDER = Path(__file__).parent


def rephrase_prompt(request: DecisionTreeRequest) -> str:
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


def check_prompt(forest: Forest) -> str:
    """One checker's prompt: the task, the rare items with their counts (never
    which model returned them), and the common items' titles for context."""
    return _rendered(
        "check",
        {
            "task": forest.request.prompt,
            "rare_items": _rare_items(forest),
            "common_titles": _common_titles(forest),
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


def _rare_items(forest: Forest) -> str:
    """The rare items for a checker: id, title, where it is, its detail and
    how many of the answered trees returned it; `(none)` when there are none."""
    blocks = [_rare_item(item, forest.answered_trees) for item in forest.rare_items]
    return "\n\n".join(blocks) or "(none)"


def _rare_item(item: MergedItem, answered: int) -> str:
    """One rare item for a checker, with no word on which model returned it."""
    return (
        f"- [{item.id}] {item.title} (returned by {item.trees} of {answered} trees)\n"
        f"  where: {item.where}\n"
        f"  {item.detail}"
    )


def _common_titles(forest: Forest) -> str:
    """The common items by title, for a checker judging duplicates."""
    lines = [f"- {item.title}" for item in forest.common_items]
    return "\n".join(lines) or "(none)"


def _one_line(text: str) -> str:
    """A text on one line: line breaks as spaces, so a finding stays one line."""
    return text.replace("\r", " ").replace("\n", " ")


def _rendered(name: str, values: dict[str, object]) -> str:
    """The template `name.md` in this folder with `values` filled in. Values
    are never re-parsed, so a `$` in the task (or a wording) is safe."""
    text = (FOLDER / f"{name}.md").read_text(encoding="utf-8")
    return Template(text).substitute(values)
