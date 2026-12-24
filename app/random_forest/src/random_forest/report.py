"""The run's files: answers.json saved before anything else can fail,
result.json with everything, and report.md for a human. The JSON and the
markdown are pure functions of the forest; saving makes the output folder
and writes the files."""

import json
from pathlib import Path

from random_forest.contract import (
    Checker,
    Decision,
    Importance,
    MergedItem,
    RandomForestOutcome,
    Spend,
    WhyRare,
)
from random_forest.forest import Forest

ANSWERS = "answers.json"  # what the trees answered, saved before anything else
RESULT = "result.json"  # everything about the run, for code
REPORT = "report.md"  # the run for a human

_CATEGORIES: list[tuple[str, Decision]] = [
    ("Common", Decision.common),
    ("Rare, kept", Decision.kept),
    ("Disputed: you decide", Decision.disputed),
    ("Rare, dropped", Decision.dropped),
]


def answers_json(forest: Forest) -> str:
    """The trees' answers as JSON: the request, the wordings and every
    answer (failed trees included, with their failure)."""
    payload = {
        "request": forest.request.model_dump(mode="json"),
        "wordings": forest.wordings,
        "answers": [answer.model_dump(mode="json") for answer in forest.answers],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def result_json(forest: Forest) -> str:
    """Everything about the run as JSON: everything the forest has (its
    `llm_spend` is the rephrase and merge calls alone), plus `spend`, the
    total, `decisions`, the counts per decision, and `failed_trees`."""
    payload = forest.model_dump(mode="json")
    payload["spend"] = forest.total_spend.model_dump(mode="json")
    payload["decisions"] = {
        decision.value: count for decision, count in forest.outcome().decisions.items()
    }
    payload["failed_trees"] = forest.failed_trees
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def save_answers(forest: Forest) -> str:
    """`answers.json` in the output folder, made if needed; its path. Saved
    as soon as the trees answered, so a later failure loses nothing."""
    folder = Path(forest.request.output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ANSWERS
    path.write_text(answers_json(forest), encoding="utf-8")
    return str(path)


def save_report(forest: Forest) -> RandomForestOutcome:
    """The run's files in the output folder (made if needed): answers.json,
    then result.json and report.md; and the outcome the workflow returns."""
    save_answers(forest)
    folder = Path(forest.request.output_dir)
    result_path = folder / RESULT
    report_path = folder / REPORT
    result_path.write_text(result_json(forest), encoding="utf-8")
    report_path.write_text(report_md(forest), encoding="utf-8")
    return forest.outcome(report_path=str(report_path), result_path=str(result_path))


def report_md(forest: Forest) -> str:
    """The run for a human: the task, one line on its size, a table of all
    the items, the items by decision (empty sections left out), then the
    wordings, the failed trees and checkers, the notes and the spend."""
    parts = [
        "# Random forest",
        f"## Task\n\n{forest.request.prompt}",
        _size_line(forest),
        "Each worker's prompt, answer and own report are in `workers/`.",
        _items_table(forest),
        *_category_sections(forest),
        _wordings_section(forest),
        _failed_section(forest),
        _checkers_section(forest),
        _notes_section(forest),
        _spend_section(forest),
    ]
    return "\n\n".join(parts) + "\n"


def _size_line(forest: Forest) -> str:
    """One line on the size: models x wordings x executions trees asked for,
    and how many of them answered."""
    request = forest.request
    total = len(request.models) * request.variations * request.executions
    return (
        f"{len(request.models)} models x {request.variations} wordings x "
        f"{request.executions} executions = {total} trees, {forest.answered_trees} answered"
    )


def _items_table(forest: Forest) -> str:
    """A table of all the items: id, title, importance breakdown, trees as
    `6 of 12`, one column per model as `6 of 6` (its answered trees), and
    the decision."""
    labels = [model.label for model in forest.request.models]
    totals = _answered_by_model(forest)
    header = ["id", "title", "importance", "trees", *labels, "decision"]
    rows = [_row(header), _row(["---"] * len(header))]
    for item in forest.items:
        rows.append(_item_row(forest, item, labels, totals))
    return "## Items\n\n" + "\n".join(rows)


def _item_row(forest: Forest, item: MergedItem, labels: list[str], totals: dict[str, int]) -> str:
    """One table row for an item: its importance counts, its trees of the
    answered trees, and per model its trees of that model's answered trees."""
    cells = [
        item.id,
        item.title,
        _importance_cell(item),
        f"{item.trees} of {forest.answered_trees}",
        *[f"{item.by_model.get(label, 0)} of {totals.get(label, 0)}" for label in labels],
        item.decision.value,
    ]
    return _row(cells)


def _importance_cell(item: MergedItem) -> str:
    """Compact importance distribution for the summary table: `3C 2I 1M`."""
    return (
        f"{item.by_importance.get(Importance.critical, 0)}C "
        f"{item.by_importance.get(Importance.important, 0)}I "
        f"{item.by_importance.get(Importance.minor, 0)}M"
    )


def _row(cells: list[str]) -> str:
    """One markdown table row, every cell escaped for a table."""
    return "| " + " | ".join(_cell(cell) for cell in cells) + " |"


def _cell(text: str) -> str:
    """A table cell: newlines as spaces and `|` escaped, so a title cannot
    break the table."""
    return text.replace("\r", " ").replace("\n", " ").replace("|", "\\|")


def _answered_by_model(forest: Forest) -> dict[str, int]:
    """Answered trees per model label, over the trees that answered."""
    totals: dict[str, int] = {}
    for answer in forest.answered:
        label = answer.tree.model.label
        totals[label] = totals.get(label, 0) + 1
    return totals


def _answered_by_wording(forest: Forest) -> dict[int, int]:
    """Answered trees per wording number, over the trees that answered."""
    totals: dict[int, int] = {}
    for answer in forest.answered:
        totals[answer.tree.wording] = totals.get(answer.tree.wording, 0) + 1
    return totals


def _category_sections(forest: Forest) -> list[str]:
    """One section per decision, in report order, empty ones left out."""
    sections = []
    for heading, decision in _CATEGORIES:
        items = [item for item in forest.items if item.decision == decision]
        if items:
            sections.append(_category_section(forest, heading, items))
    return sections


def _category_section(forest: Forest, heading: str, items: list[MergedItem]) -> str:
    """One decision's items, each with its detail, where, counts and votes."""
    blocks = [f"## {heading}"]
    blocks.extend(_item_block(forest, item) for item in items)
    return "\n\n".join(blocks)


def _item_block(forest: Forest, item: MergedItem) -> str:
    """One item in full: detail, where, trees counts (overall, per model,
    per wording) and every vote with its why and reason."""
    parts = [f"### {item.id} {item.title}", item.detail or "(no detail)"]
    lines = _count_lines(forest, item)
    if item.where:
        lines = [f"- where: {item.where}", *lines]
    lines.extend(_vote_lines(item))
    parts.append("\n".join(lines))
    return "\n\n".join(parts)


def _count_lines(forest: Forest, item: MergedItem) -> list[str]:
    """The item's counts as lines: its trees of the answered trees, then per
    model and per wording the same, of that model's or wording's trees."""
    by_model = _answered_by_model(forest)
    by_wording = _answered_by_wording(forest)
    model_counts = ", ".join(
        f"{model.label} {item.by_model.get(model.label, 0)} of {by_model.get(model.label, 0)}"
        for model in forest.request.models
    )
    wording_counts = ", ".join(
        f"wording {number} {item.by_wording.get(number, 0)} of {total}"
        for number, total in sorted(by_wording.items())
    )
    importance_counts = (
        f"{item.by_importance.get(Importance.critical, 0)} critical, "
        f"{item.by_importance.get(Importance.important, 0)} important, "
        f"{item.by_importance.get(Importance.minor, 0)} minor"
    )
    return [
        f"- importance: {importance_counts}",
        f"- trees: {item.trees} of {forest.answered_trees}",
        f"- by model: {model_counts or '(none)'}",
        f"- by wording: {wording_counts or '(none)'}",
    ]


def _vote_lines(item: MergedItem) -> list[str]:
    """The item's votes, one line each: checker, keep or drop, why (and
    importance when kept and stated), reason. A counted duplicate vote names
    what it duplicates; a vote that was not counted ends with why not."""
    lines = []
    for vote in item.votes:
        detail = (
            f"{vote.why.value}, {vote.importance.value}"
            if vote.keep and vote.importance is not None
            else vote.why.value
        )
        line = f"- vote {vote.model}: {'keep' if vote.keep else 'drop'} ({detail}): {vote.reason}"
        if vote.why is WhyRare.duplicate and vote.duplicate_of and not vote.ignored:
            line += f" (duplicate of {vote.duplicate_of})"
        if vote.ignored:
            line += f" (not counted: {vote.ignored})"
        lines.append(line)
    return lines


def _wordings_section(forest: Forest) -> str:
    """The wordings the trees were asked in, numbered from 1."""
    lines = [f"{number}. {wording}" for number, wording in enumerate(forest.wordings, start=1)]
    return "## Wordings\n\n" + ("\n".join(lines) if lines else "None.")


def _failed_section(forest: Forest) -> str:
    """The trees that gave no answer, each with its failure."""
    lines = [f"- {answer.tree.name}: {answer.failure}" for answer in forest.failed]
    return "## Failed trees\n\n" + ("\n".join(lines) if lines else "None.")


def _checkers_section(forest: Forest) -> str:
    """The checkers, each with its failure, or that it voted — and on which
    rare items it cast no vote, when it stayed silent on some."""
    lines = [f"- {checker.model}: {_checker_status(checker)}" for checker in forest.checkers]
    return "## Checkers\n\n" + ("\n".join(lines) if lines else "None.")


def _checker_status(checker: Checker) -> str:
    """One checker's status: its failure (plus any missing items on partial
    batch failure), else `ok`, naming the rare items it did not vote on when
    it missed some."""
    if checker.failure:
        if checker.missing:
            return f"{checker.failure}; no vote on {', '.join(checker.missing)}"
        return checker.failure
    if checker.missing:
        return f"ok; no vote on {', '.join(checker.missing)}"
    return "ok"


def _notes_section(forest: Forest) -> str:
    """What went wrong and how the run went on, one line each."""
    lines = [f"- {note}" for note in forest.notes]
    return "## Notes\n\n" + ("\n".join(lines) if lines else "None.")


def _spend_section(forest: Forest) -> str:
    """The spend: the total, the rephrase and merge calls, the trees and the
    checkers, one line each."""
    lines = [
        f"- total: {_spend_line(forest.total_spend)}",
        f"- rephrase and merge calls: {_spend_line(forest.llm_spend)}",
        f"- trees: {_spend_line(_added([a.spend for a in forest.answers]))}",
        f"- checkers: {_spend_line(_added([c.spend for c in forest.checkers]))}",
    ]
    return "## Spend\n\n" + "\n".join(lines)


def _spend_line(spend: Spend) -> str:
    """One spend as one line: cost, tokens (cache reads and writes among
    them), jobs and unknowns."""
    return (
        f"cost_usd={spend.cost_usd:g}, input_tokens={spend.input_tokens}, "
        f"output_tokens={spend.output_tokens}, cache_read_tokens={spend.cache_read_tokens}, "
        f"cache_write_tokens={spend.cache_write_tokens}, jobs={spend.jobs}, "
        f"unknown={spend.unknown}"
    )


def _added(spends: list[Spend]) -> Spend:
    """A list of spends summed into one."""
    total = Spend()
    for spend in spends:
        total = total + spend
    return total
