"""What the random_forest workflow passes around: the request that starts it,
the wordings the rephraser states, what one tree states, the findings the
merger groups, what the checkers vote, the merged items with their counts and
decisions, and the outcome the workflow returns."""

from collections import Counter
from enum import StrEnum
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

from random_forest.settings.load import settings


class Model(BaseModel):
    """One model a tree can run on: its provider and its model name."""

    provider: str = Field(description="The provider that serves the model.")
    name: str = Field(description="The model name as the provider knows it.")

    @field_validator("provider", "name")
    @classmethod
    def part_is_given(cls, part: str) -> str:
        """No model without both a provider and a name."""
        if not part.strip():
            raise ValueError("a model needs a non-empty provider and name")
        return part

    @property
    def label(self) -> str:
        """The model's name with `/` as `-`: one short name for folders and columns."""
        return self.name.replace("/", "-")


def model_of(text: str) -> Model:
    """The model named by `text`. `claude:haiku` is provider claude, model
    haiku: the part before the first colon is a provider only when it contains
    no `/`. Otherwise (`ollama/qwen3.8:27b`) the whole text is the name and
    the provider is the settings default, because a name may itself carry a
    colon after a slash. An empty name is refused."""
    stripped = text.strip()
    if not stripped:
        raise ValueError("model name must be non-empty")
    head, separator, tail = stripped.partition(":")
    if separator and "/" not in head:
        if not head.strip() or not tail.strip():
            raise ValueError(f"model {text!r} must name a provider and a model")
        return Model(provider=head.strip(), name=tail.strip())
    return Model(provider=settings.random_forest.provider, name=stripped)


class RandomForestRequest(BaseModel):
    """One task to ask many times: the author's prompt, the models that
    answer it, how many wordings and executions per model, the folder the
    trees work in (read-only by instruction), where the run's files land,
    and the share at or below which an item counts as rare."""

    prompt: str = Field(description="The task, in the author's own wording (wording 1).")
    models: list[Model] = Field(
        default_factory=lambda: [model_of(name) for name in settings.random_forest.models],
        description="The models that answer; each a `provider:model` text or a Model.",
    )
    variations: int = Field(
        default_factory=lambda: settings.random_forest.variations,
        description="Wordings of the task per model; wording 1 is the author's prompt.",
    )
    executions: int = Field(
        default_factory=lambda: settings.random_forest.executions,
        description="Times each model answers each wording.",
    )
    workdir: str = Field(
        description="Absolute folder the trees and checkers work in; they change no file there.",
    )
    output_dir: str = Field(
        description="Absolute folder of this run alone: its answers.json, result.json and "
        "report.md land here; never inside workdir, so a tree cannot find an earlier answer.",
    )
    rare_share: float = Field(
        default_factory=lambda: settings.random_forest.rare_share,
        description="An item returned by at most this share of the answered trees is rare.",
    )

    @field_validator("prompt")
    @classmethod
    def prompt_is_given(cls, prompt: str) -> str:
        """No task, no trees."""
        if not prompt.strip():
            raise ValueError("prompt must be non-empty")
        return prompt

    @field_validator("models", mode="before")
    @classmethod
    def models_from_texts(cls, value: object) -> object:
        """Model texts (`claude:haiku`, `ollama/qwen3.8:27b`) become Models."""
        if isinstance(value, list | tuple):
            return [model_of(item) if isinstance(item, str) else item for item in value]
        return value

    @field_validator("workdir", "output_dir")
    @classmethod
    def folder_is_absolute(cls, folder: str, info: ValidationInfo) -> str:
        """The folder, `~` expanded, an absolute path."""
        expanded = Path(folder).expanduser()
        if not expanded.is_absolute():
            raise ValueError(f"{info.field_name} must be an absolute path, got {folder!r}")
        return str(expanded)

    @model_validator(mode="after")
    def request_is_consistent(self) -> Self:
        """Every cross-field rule: models given and uniquely labelled, sizes
        sane and within max_trees, rare_share strictly between 0 and 1, and
        neither folder inside the other."""
        if not self.models:
            raise ValueError("at least one model is required")
        _check_model_labels(self.models)
        _check_sizes(self)
        if not 0 < self.rare_share < 1:
            raise ValueError(f"rare_share must be strictly between 0 and 1, got {self.rare_share}")
        _check_output_outside_workdir(self.workdir, self.output_dir)
        return self


def _check_model_labels(models: list[Model]) -> None:
    """Refuse two models with one label: counts are kept per model label, so
    two models under one label could not be told apart."""
    repeated = sorted(
        label for label, count in Counter(m.label for m in models).items() if count > 1
    )
    if repeated:
        raise ValueError(
            "two models share the label "
            + ", ".join(repr(label) for label in repeated)
            + ": labels come from the model name, so give each model a distinct name"
        )


def _check_sizes(request: RandomForestRequest) -> None:
    """Refuse variations or executions below 1, and a request for more trees
    than max_trees (the refusal says how many were asked for and the limit)."""
    if request.variations < 1:
        raise ValueError(f"variations must be at least 1, got {request.variations}")
    if request.executions < 1:
        raise ValueError(f"executions must be at least 1, got {request.executions}")
    total = len(request.models) * request.variations * request.executions
    limit = settings.random_forest.max_trees
    if total > limit:
        raise ValueError(
            f"{total} trees requested ({len(request.models)} models x {request.variations} "
            f"wordings x {request.executions} executions) exceeds max_trees {limit}"
        )


def _check_output_outside_workdir(workdir: str, output_dir: str) -> None:
    """Refuse either folder equal to or inside the other (resolved paths):
    a tree must never find an earlier answer in the output folder, and a
    tree working there must never read the other trees' saved answers."""
    work = Path(workdir).resolve()
    output = Path(output_dir).resolve()
    if output == work or output.is_relative_to(work):
        raise ValueError(
            f"output_dir {output} is inside workdir {work}: the output folder may not be "
            "inside the folder the trees work in"
        )
    if work.is_relative_to(output):
        raise ValueError(
            f"workdir {work} is inside output_dir {output}: the folder the trees work in "
            "may not be inside the output folder"
        )


class Wordings(BaseModel):
    """What the rephraser states: the task in other wordings (the author's
    own wording is wording 1 and is not stated again)."""

    wordings: list[str]


class Importance(StrEnum):
    """How critical an item is to the whole answer, self-estimated by a tree
    (and by a checker keeping a rare item)."""

    critical = "critical"  # changes the core decision, architecture or conclusion if missed
    important = "important"  # meaningfully improves the answer and is worth addressing
    minor = "minor"  # useful detail, edge case or polish


class Item(BaseModel):
    """One item one tree states: a short title, what and why with the
    evidence or reasoning, where (a file:line, url or section; empty when
    none), and how critical it is to the whole answer. A blank title or
    detail is refused at submission, by pattern."""

    title: str = Field(pattern=r"\S")
    detail: str = Field(pattern=r"\S")
    where: str = ""
    importance: Importance = Field(
        description="How critical this item is to the whole answer: critical, important or minor."
    )


class Items(BaseModel):
    """What one tree states: its items, none merged and none repeated. An
    empty list is a valid answer."""

    items: list[Item]


class Tree(BaseModel):
    """One model answering one wording once. Wordings and executions are
    counted from 1; models x wordings x executions trees make the forest."""

    model: Model
    wording: int = Field(ge=1, description="1-based wording number.")
    execution: int = Field(ge=1, description="1-based execution number.")

    @property
    def name(self) -> str:
        """`tree/<label>/w<wording>/e<execution>`: the tree's one name."""
        return f"tree/{self.model.label}/w{self.wording}/e{self.execution}"


class Spend(BaseModel):
    """What the calls cost, summed from the outcomes that carry it."""

    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    jobs: int = 0
    unknown: int = Field(default=0, description="Calls that reported no usage, or a partial one.")

    def __add__(self, other: "Spend") -> "Spend":
        """Two spends summed field by field."""
        return Spend(
            cost_usd=self.cost_usd + other.cost_usd,
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
            jobs=self.jobs + other.jobs,
            unknown=self.unknown + other.unknown,
        )


class Answer(BaseModel):
    """What one tree returned: its items, or the failure that stopped it."""

    tree: Tree
    items: list[Item] = Field(default_factory=list)
    failure: str = Field(default="", description="Why the tree gave no answer; empty when it did.")
    spend: Spend = Field(default_factory=Spend)

    @property
    def ok(self) -> bool:
        """The tree answered (its items may still be an empty list)."""
        return not self.failure


class Finding(BaseModel):
    """One item with an id (`f1`, `f2`, ...): what a tree returned, named once
    so the merger can group ids and the counts can trace back."""

    id: str
    tree: Tree
    item: Item


class Group(BaseModel):
    """One group the merger states: a short neutral title and the finding
    ids that mean the same underlying thing."""

    title: str
    members: list[str] = Field(description="Finding ids (`f1`, ...) in this group.")


class Grouping(BaseModel):
    """What the merger states: every finding id in exactly one group."""

    groups: list[Group]


class WhyRare(StrEnum):
    """Why an item was rare, as a checker states it."""

    valuable = "valuable"  # valid, relevant and adds real signal the other trees missed
    wrong = "wrong"  # factually false or contradicts the evidence
    out_of_scope = "out_of_scope"  # valid, but not what was asked for
    duplicate = "duplicate"  # a common or other rare item says it already
    weak = "weak"  # trivial, vague or unsupported filler


class Vote(BaseModel):
    """One checker's vote on one rare item, as the checker states it."""

    item: str = Field(description="The merged item's id (`I01`, ...) voted on.")
    keep: bool
    why: WhyRare
    importance: Importance | None = Field(
        default=None,
        description="How critical the item is to the whole answer; given when `keep` is true, "
        "null or omitted when `keep` is false.",
    )
    duplicate_of: str = Field(
        default="",
        description="The id of the item that says it already; only for `duplicate`.",
    )
    reason: str = Field(pattern=r"\S")


class Votes(BaseModel):
    """What one checker states: one vote per rare item."""

    votes: list[Vote]


class CheckerVote(BaseModel):
    """One checker's vote on one merged item, with the checker's label:
    how a kept, dropped or disputed decision is traced back."""

    model: str = Field(description="The checker's label (its model's label).")
    keep: bool
    why: WhyRare
    importance: Importance | None = Field(
        default=None,
        description="How critical the checker judged the item when keeping it.",
    )
    duplicate_of: str = Field(
        default="",
        description="The id this vote says the item duplicates; only for `duplicate`.",
    )
    reason: str
    ignored: str = Field(
        default="",
        description="Why this vote is not counted, in one short phrase; empty when it counts.",
    )


class Decision(StrEnum):
    """What became of a merged item after the rare check."""

    common = "common"  # not rare: returned by enough trees
    kept = "kept"  # rare, but more checkers voted keep than drop
    disputed = "disputed"  # rare, and the votes tied or there were none: for the human
    dropped = "dropped"  # rare, and more checkers voted drop than keep


class MergedItem(BaseModel):
    """A group of findings that mean the same thing, counted: in how many
    distinct trees it came back (overall, per model, per wording), whether
    it is rare, the checkers' votes and the decision they decided."""

    id: str = Field(description="`I01`, `I02`, ... in most-trees-first order.")
    title: str
    detail: str
    where: str = ""
    members: list[str] = Field(description="The finding ids (`f1`, ...) in this group.")
    trees: int = Field(description="Distinct trees that returned it; one tree counts once.")
    share: float = Field(description="Its trees over the answered trees.")
    by_model: dict[str, int] = Field(description="Distinct trees per model label, zeros included.")
    by_wording: dict[int, int] = Field(
        description="Distinct trees per wording number, zeros included."
    )
    by_importance: dict[Importance, int] = Field(
        default_factory=lambda: dict.fromkeys(Importance, 0),
        description="Distinct trees per importance level, zeros included; a tree listing the "
        "item twice counts once at its highest importance.",
    )
    rare: bool
    votes: list[CheckerVote] = Field(default_factory=list)
    decision: Decision = Decision.common


class Checker(BaseModel):
    """One checker run: the checker's label, its failure when it gave no
    votes, and what it cost."""

    model: str = Field(description="The checker's label (its model's label).")
    failure: str = Field(
        default="", description="Why the checker gave no votes; empty when it did."
    )
    missing: list[str] = Field(
        default_factory=list,
        description="The rare items this checker did not vote on.",
    )
    spend: Spend = Field(default_factory=Spend)


class WorkerRecord(BaseModel):
    """One model call of a run, kept whole: the prompt exactly as this
    workflow built it (af adds the submission instructions after it when a
    coder runs), what it submitted as output, the report it submitted (a
    coder job's; an llm call has none), its session id, why it failed, how
    long it took and what it cost. `session_id` is empty when unknown,
    `failure` empty when the worker worked, and `duration_sec` None when
    unknown."""

    name: str = Field(description="The worker's name (`rephrase`, `tree/<label>/w1/e1`, ...).")
    provider: str
    model: str
    prompt: str = Field(
        description="The prompt exactly as this workflow built it; af adds the submission "
        "instructions after it when a coder runs."
    )
    output: dict[str, Any] | None = Field(
        default=None, description="What the worker submitted, exactly as submitted."
    )
    report: dict[str, Any] | None = Field(
        default=None, description="The worker's own report; an llm call has none."
    )
    session_id: str = ""
    failure: str = ""
    duration_sec: float | None = None
    spend: Spend = Field(default_factory=Spend)


class RandomForestOutcome(BaseModel):
    """What the workflow returns: where the run landed, how many trees ran
    and failed, how the items were decided, and the total spend."""

    output_dir: str
    report_path: str
    result_path: str
    trees: int
    failed_trees: int
    decisions: dict[Decision, int]
    spend: Spend
