"""What the article workflow passes around: the request that starts it, the
structure the structure job states, the materials the research jobs find and
the judge grades, what the links and write jobs state, and the outcome the
workflow returns."""

import re
from datetime import date
from enum import StrEnum
from pathlib import Path

from factory_settings import vault
from pydantic import BaseModel, Field, field_validator

from article.settings.load import settings

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
TOPIC_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def name_problem(name: str) -> str:
    """Why `name` is not a folder name (lowercase letters, digits, `_`, `-`); empty when it is."""
    if NAME_PATTERN.match(name):
        return ""
    return f"name must be lowercase letters, digits, '_' or '-', got {name!r}"


def topic_problem(topic: str) -> str:
    """Why `topic` is not a research_topics folder name (snake_case); empty when it is."""
    if TOPIC_PATTERN.match(topic):
        return ""
    return f"topic must be snake_case, got {topic!r}"


def media_dir() -> Path:
    """<vault>/knowledge/media: where articles land unless a run says otherwise."""
    return vault.workdir() / settings.article.media


class Coder(BaseModel):
    """Who runs one role's jobs: the provider and its model."""

    provider: str
    model: str = Field(default="", description="Empty = the harness's default model.")


class ArticleRequest(BaseModel):
    """One sketch or topic to research and write up as an article."""

    sketch: str = Field(description="The article's sketch (outline, notes) or just its topic.")
    name: str = Field(default="", description="Folder name; empty = the one the structure picks.")
    topic: str = Field(
        default="",
        description="research_topics folder the distilled materials are filed under; "
        "empty = the one the structure picks.",
    )
    date: str = Field(
        default_factory=lambda: date.today().isoformat(),
        description="YYYY-MM-DD, the folder's prefix: <media>/<date>-<name>.",
    )
    media: str = Field(
        default_factory=lambda: str(media_dir()),
        description="Absolute media folder this run lands under.",
    )
    root: str = Field(
        default_factory=lambda: str(vault.research_topics_dir()),
        description="Absolute research_topics root the materials are filed under.",
    )
    materials_per_section: int = Field(
        default_factory=lambda: settings.article.materials_per_section,
        ge=1,
        description="Graded materials kept per research section, best first; an explain "
        "section keeps at most [article] materials_per_explain of them.",
    )
    structurer: Coder = Field(
        default_factory=lambda: _coder(settings.structurer.provider, settings.structurer.model)
    )
    researcher: Coder = Field(
        default_factory=lambda: _coder(settings.researcher.provider, settings.researcher.model)
    )
    linker: Coder = Field(
        default_factory=lambda: _coder(settings.linker.provider, settings.linker.model)
    )
    writer: Coder = Field(
        default_factory=lambda: _coder(settings.writer.provider, settings.writer.model)
    )

    @field_validator("sketch")
    @classmethod
    def sketch_is_given(cls, sketch: str) -> str:
        """No sketch, no article."""
        if not sketch.strip():
            raise ValueError("sketch must be non-empty")
        return sketch

    @field_validator("name")
    @classmethod
    def name_is_a_folder(cls, name: str) -> str:
        """Empty, or one plain folder name."""
        problem = name_problem(name) if name else ""
        if problem:
            raise ValueError(problem)
        return name

    @field_validator("topic")
    @classmethod
    def topic_is_snake_case(cls, topic: str) -> str:
        """Empty, or a snake_case topic folder."""
        problem = topic_problem(topic) if topic else ""
        if problem:
            raise ValueError(problem)
        return topic

    @field_validator("date")
    @classmethod
    def date_is_iso(cls, value: str) -> str:
        """YYYY-MM-DD."""
        if not DATE_PATTERN.match(value):
            raise ValueError(f"date must be YYYY-MM-DD, got {value!r}")
        return value

    @field_validator("media", "root")
    @classmethod
    def folder_is_absolute(cls, folder: str) -> str:
        """The folder, `~` expanded, an absolute path."""
        return vault.chosen_root(folder)


def _coder(provider: str, model: str) -> Coder:
    return Coder(provider=provider, model=model)


class SectionKind(StrEnum):
    """How a section is made: from the author's notes, from research, or as
    a pointer to an article the knowledge base already has."""

    explain = "explain"  # the author's notes are the text; research adds a reference or two
    research = "research"  # the sketch gives a title or a line; research fills the section
    pointer = "pointer"  # a short summary of a named article plus its link; no research


class Section(BaseModel):
    """One section of the article as the structure job planned it: a topic of
    the sketch (one heading, one section), with the author's own notes for it
    and the main points it makes."""

    nn: str = Field(description="`01`, `02`, ...: its place in the reading order.")
    slug: str = Field(description="snake_case, names its research file.")
    title: str
    parent: str = Field(default="", description="The nn of the section it sits under; empty top.")
    kind: SectionKind = Field(
        default=SectionKind.research,
        description="explain: the author's notes are the text; research: the sketch only names "
        "it; pointer: a short summary of an existing article plus its link.",
    )
    question: str = Field(description="The one question this section answers for the reader.")
    points: list[str] = Field(
        description="The main points it makes, one sentence each: the author's sentences "
        "verbatim where the sketch has them, the job's own only where it does not."
    )
    notes: str = Field(
        default="",
        description="The author's text for this section, verbatim from the sketch; empty when "
        "the sketch has none. Required for explain and pointer sections.",
    )
    pointer_to: str = Field(
        default="",
        description="pointer only: the article summarised, a folder relative to the vault "
        "(`knowledge/media/<date>-<name>`); empty when the author inserts the link.",
    )
    added: bool = Field(
        default=False, description="Not in the sketch: the structure job added it as a gap."
    )
    extend: bool = Field(
        default=False,
        description="The author asked for this section to be completed beyond the notes (its "
        "list is a direction, not the full set): research finds what is missing and the "
        "writer adds it, marked as an addition.",
    )


class ArticleStructure(BaseModel):
    """What the structure job states: the article's name, title, reader,
    the research topic its materials are filed under, its sections, the
    author's instructions it read in the sketch, and what it would tell the
    author instead of correcting the sketch."""

    name: str = Field(description="Folder name: lowercase letters, digits, '_' or '-'.")
    title: str = Field(description="States the reader's question.")
    reader: str = Field(description="One sentence: who reads it and what they can do after.")
    topic: str = Field(
        description="The research_topics folder, snake_case: one that exists, or a new "
        "one the workflow creates from topic_title and topic_desc."
    )
    topic_title: str = Field(
        default="",
        description="Display title of a new topic ('AI Cost Optimisation'); empty for an "
        "existing one.",
    )
    topic_desc: str = Field(
        default="",
        description="One-line description of a new topic, as the research_topics index "
        "describes topics; required when the topic does not exist yet, empty otherwise.",
    )
    sections: list[Section]
    author_instructions: str = Field(
        default="",
        description="The author's instructions to the writer found in the sketch (how many "
        "references, style, what to link), verbatim; empty when there are none.",
    )
    notes_to_author: list[str] = Field(
        default_factory=list,
        description="What looks wrong, outdated or missing in the sketch, one line each, "
        "with the section nn; the sketch itself is never corrected.",
    )

    def added_sections(self) -> list[str]:
        """`nn title` of every section the structure job added to the sketch."""
        return [f"{item.nn} {item.title}" for item in self.sections if item.added]


class Material(BaseModel):
    """One material a research job found for a section: in the knowledge base
    (with its origin) or on the web, then its grade."""

    url: str = Field(description="The source's url; for a KB entry, its source url if known.")
    title: str
    kind: str = Field(description="paper, article, video, repo, thread or kb.")
    abstract: str
    origin: str = Field(
        default="", description="KB folder relative to the vault, `knowledge/...`; empty web."
    )
    relevance: float | None = Field(default=None, description="The judge's 0-1; empty ungraded.")
    authority: str = Field(default="", description="The authority the judge picked.")


class Found(BaseModel):
    """What one research job writes to <folder>/research/<nn>_<slug>.json."""

    materials: list[Material]


class FoundPath(BaseModel):
    """What a research job states: the file is big, only its path is stated."""

    materials_path: str


class SectionMaterials(BaseModel):
    """One section's materials: as found, then graded and cut to the best."""

    nn: str
    materials: list[Material]


class PlannedMaterial(BaseModel):
    """One kept material, named once however many sections kept it: a KB
    entry is linked in place, a web one is distilled."""

    key: str = Field(description="`kb-01` for a KB entry, `src-01` for one to distill.")
    sections: list[str] = Field(description="The nn of every section it was kept for.")
    url: str
    title: str
    origin: str = Field(default="", description="KB folder relative to the vault; empty web.")


class MaterialStatus(StrEnum):
    """What became of a kept material: linked in place, distilled, or skipped."""

    linked = "linked"
    distilled = "distilled"
    skipped = "skipped"


class MaterialOutcome(BaseModel):
    """One kept material after the distill fan-out: where it lives in the KB."""

    key: str = Field(description="`kb-01` for a KB entry, `src-01` for a distilled one.")
    sections: list[str] = Field(description="The nn of every section it was kept for.")
    url: str
    title: str
    status: MaterialStatus
    path: str = Field(default="", description="Absolute KB folder; empty when skipped.")
    reason: str = Field(default="", description="Why a skipped material never landed.")


class Indexed(BaseModel):
    """What the links job states: the index it wrote."""

    index_path: str


class Written(BaseModel):
    """What the write job states: the article it wrote, its length, and the
    notes-to-the-author file beside it (empty when it had nothing to note)."""

    article_path: str
    words: int
    notes_path: str = Field(
        default="",
        description="The absolute notes_to_author.md the writer wrote beside the article; "
        "empty when there was nothing to note. The article itself never carries them.",
    )


class Spend(BaseModel):
    """What the jobs cost, summed from the job outcomes that carry it."""

    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    jobs: int = 0
    unknown: int = Field(default=0, description="Jobs that reported no usage, or a partial one.")

    def __add__(self, other: "Spend") -> "Spend":
        return Spend(
            cost_usd=self.cost_usd + other.cost_usd,
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            jobs=self.jobs + other.jobs,
            unknown=self.unknown + other.unknown,
        )


class ArticleOutcome(BaseModel):
    """What the workflow returns: where the article landed and what it was built from."""

    folder: str
    index_path: str
    article_path: str
    words: int
    notes_path: str = Field(
        default="", description="notes_to_author.md beside the article; empty when none."
    )
    structure: ArticleStructure
    materials: list[MaterialOutcome]
    spend: Spend
    added_sections: list[str] = Field(
        default_factory=list, description="`nn title` of every section not in the sketch."
    )
    notes_to_author: list[str] = Field(
        default_factory=list, description="What the structure job would tell the author."
    )
