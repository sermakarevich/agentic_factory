"""The forest: every tree a request asks for, the wordings it is asked in,
and the state the workflow grows as the trees, the merger and the checkers
finish."""

from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, Field

from random_forest.contract import (
    Answer,
    Checker,
    Decision,
    Finding,
    MergedItem,
    RandomForestOutcome,
    RandomForestRequest,
    Spend,
    Tree,
)


def trees_of(request: RandomForestRequest) -> list[Tree]:
    """Every tree the request asks for: models x wordings x executions, each
    model in turn, each wording in turn, each execution in turn."""
    return [
        Tree(model=model, wording=wording, execution=execution)
        for model in request.models
        for wording in range(1, request.variations + 1)
        for execution in range(1, request.executions + 1)
    ]


def wordings_of(request: RandomForestRequest, rewrites: list[str]) -> list[str]:
    """The request's wordings, exactly `variations` long: the author's prompt
    first, then the non-blank rewrites with duplicates (of each other or of
    the prompt) removed, padded by cycling through those rewrites when too
    few came back. When no rewrite survives, the prompt itself repeats, so
    the length still holds."""
    wordings = [request.prompt]
    cleaned = _cleaned_rewrites(request, rewrites)
    index = 0
    while len(wordings) < request.variations:
        wordings.append(cleaned[index % len(cleaned)] if cleaned else request.prompt)
        index += 1
    return wordings


def rare_batches(rare_items: Sequence[MergedItem], max_items: int) -> list[list[MergedItem]]:
    """The rare items split in order into batches of at most `max_items`;
    empty when there are no rare items."""
    if max_items < 1:
        raise ValueError(f"max_items must be at least 1, got {max_items}")
    return [list(rare_items[i : i + max_items]) for i in range(0, len(rare_items), max_items)]


def _cleaned_rewrites(request: RandomForestRequest, rewrites: list[str]) -> list[str]:
    """The rewrites worth using: stripped, non-blank, no duplicates, and
    never the author's prompt again."""
    seen = {request.prompt, request.prompt.strip()}
    cleaned: list[str] = []
    for rewrite in rewrites:
        text = rewrite.strip()
        if not text or text in seen:
            continue
        seen.add(text)
        cleaned.append(text)
    return cleaned


class Forest(BaseModel):
    """The run so far: the request and its wordings, the trees' answers and
    the findings named from them, notes on what went wrong and how the run
    went on, the merged items, the checkers, and the spend of the rephrase
    and merge calls alone (`llm_spend`; the total is `total_spend`)."""

    request: RandomForestRequest
    wordings: list[str] = Field(default_factory=list)
    answers: list[Answer] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    notes: list[str] = Field(
        default_factory=list,
        description="What went wrong and how the run went on, one note each.",
    )
    items: list[MergedItem] = Field(default_factory=list)
    checkers: list[Checker] = Field(default_factory=list)
    llm_spend: Spend = Field(default_factory=Spend)

    @property
    def answered(self) -> list[Answer]:
        """The trees that answered, failed trees left out."""
        return [answer for answer in self.answers if answer.ok]

    @property
    def failed(self) -> list[Answer]:
        """The trees that gave no answer, with their failure."""
        return [answer for answer in self.answers if not answer.ok]

    @property
    def answered_trees(self) -> int:
        """How many trees answered."""
        return len(self.answered)

    @property
    def failed_trees(self) -> int:
        """How many trees failed."""
        return len(self.failed)

    @property
    def rare_items(self) -> list[MergedItem]:
        """The items few trees returned, for the checkers to vote on."""
        return [item for item in self.items if item.rare]

    @property
    def common_items(self) -> list[MergedItem]:
        """The items that are not rare: returned by enough trees. (Stated by
        rarity, not by decision, so it already holds before the checkers vote.)"""
        return [item for item in self.items if not item.rare]

    @property
    def total_spend(self) -> Spend:
        """Everything spent: rephrase and merge calls, trees and checkers."""
        return _added(
            [
                self.llm_spend,
                *[a.spend for a in self.answers],
                *[c.spend for c in self.checkers],
            ]
        )

    def outcome(self, report_path: str = "", result_path: str = "") -> RandomForestOutcome:
        """What the workflow returns: where the run lands (the report and
        result paths default to the output folder), how many trees ran and
        failed, how the items were decided, and the total spend."""
        folder = Path(self.request.output_dir)
        return RandomForestOutcome(
            output_dir=str(folder),
            report_path=report_path or str(folder / "report.md"),
            result_path=result_path or str(folder / "result.json"),
            trees=len(self.answers),
            failed_trees=self.failed_trees,
            decisions=_decision_counts(self.items),
            spend=self.total_spend,
        )


def _added(spends: list[Spend]) -> Spend:
    """A list of spends summed into one."""
    total = Spend()
    for spend in spends:
        total = total + spend
    return total


def _decision_counts(items: list[MergedItem]) -> dict[Decision, int]:
    """How many items carry each decision; every decision present, zeros included."""
    counts: dict[Decision, int] = dict.fromkeys(Decision, 0)
    for item in items:
        counts[item.decision] += 1
    return counts
