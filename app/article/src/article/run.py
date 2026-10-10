"""One article run: where it lands, the folder made ready for the research
jobs, and the state the workflow grows as the jobs finish."""

from pathlib import Path

from factory_settings import vault
from pydantic import BaseModel, Field

from article.contract import (
    ArticleOutcome,
    ArticleRequest,
    ArticleStructure,
    Indexed,
    Material,
    MaterialOutcome,
    MaterialStatus,
    PlannedMaterial,
    Section,
    SectionMaterials,
    Spend,
    Written,
    name_problem,
)

RESEARCH = "research"  # the folder the research jobs write their materials files into
SKETCH = "sketch.md"  # the request's sketch, kept verbatim beside the article
INDEX = "index.md"  # the article's own index, and the media index one level up
ARTICLE = "article.md"  # the article itself
NOTES = "notes_to_author.md"  # the writer's notes to the author, never inside the article


def run_files(folder: Path) -> list[str]:
    """What an earlier run left in `folder`, relative: `sketch.md`,
    `article.md`, `notes_to_author.md`, the materials files `research/*.json`.
    The author's own files (notes, their `index.md`, `research/*.md` surveys)
    do not count."""
    found = [name for name in (SKETCH, ARTICLE, NOTES) if (folder / name).exists()]
    research = folder / RESEARCH
    if research.is_dir():
        found += sorted(f"{RESEARCH}/{path.name}" for path in research.glob("*.json"))
    return found


def located_dir(folder: Path, sketch: str) -> Path:
    """`folder` made ready for the research jobs: its research/ folder and the
    sketch. Refused when its name is no plain folder name, or it holds what
    an earlier run wrote (`run_files`): an article is never written over
    another. The author's own files there (their notes, an earlier sketch,
    their draft index.md, surveys under research/) are left as they are."""
    problem = name_problem(folder.name)
    if problem:
        raise ValueError(problem)
    if folder.exists():
        taken = run_files(folder)
        if taken:
            raise ValueError(f"{folder} already holds an article run: {', '.join(taken)}")
    (folder / RESEARCH).mkdir(parents=True, exist_ok=True)
    (folder / SKETCH).write_text(sketch, encoding="utf-8")
    return folder


def planned(kept: list[SectionMaterials]) -> list[PlannedMaterial]:
    """Every kept material once, in section order: a KB entry (`kb-01`) by its
    origin, a web one (`src-01`) by its url, with every section that kept it."""
    by_identity: dict[str, PlannedMaterial] = {}
    counts = {"kb": 0, "src": 0}
    for section in kept:
        for material in section.materials:
            identity = material.origin or material.url
            if identity in by_identity:
                by_identity[identity].sections.append(section.nn)
                continue
            prefix = "kb" if material.origin else "src"
            counts[prefix] += 1
            by_identity[identity] = _planned(f"{prefix}-{counts[prefix]:02d}", section, material)
    return list(by_identity.values())


def _planned(key: str, section: SectionMaterials, material: Material) -> PlannedMaterial:
    return PlannedMaterial(
        key=key,
        sections=[section.nn],
        url=material.url,
        title=material.title,
        origin=material.origin,
    )


def linked(material: PlannedMaterial) -> MaterialOutcome:
    """A KB entry's outcome: linked in place, at its folder in the vault."""
    return MaterialOutcome(
        key=material.key,
        sections=material.sections,
        url=material.url,
        title=material.title,
        status=MaterialStatus.linked,
        path=str(vault.workdir() / material.origin),
    )


class Article(BaseModel):
    """The run so far: the request, then the structure, the kept materials,
    their outcomes and what the jobs cost as each stage fills them in."""

    request: ArticleRequest
    structure: ArticleStructure = Field(
        default_factory=lambda: ArticleStructure(
            name="", title="", reader="", topic="", sections=[]
        )
    )
    topics: list[str] = Field(
        default_factory=list,
        description="The research_topics folders that exist; the structure picks one of them.",
    )
    kept: list[SectionMaterials] = []
    materials: list[MaterialOutcome] = []
    spend: Spend = Field(default_factory=Spend)

    @property
    def name(self) -> str:
        """The folder name: the request's, else the structure's."""
        return self.request.name or self.structure.name

    @property
    def topic(self) -> str:
        """The research topic: the request's, else the structure's."""
        return self.request.topic or self.structure.topic

    @property
    def folder(self) -> Path:
        """<media>/<date>-<name>: the article's folder."""
        return Path(self.request.media) / f"{self.request.date}-{self.name}"

    @property
    def media_index(self) -> Path:
        """<media>/index.md: the list every article is added to."""
        return Path(self.request.media) / INDEX

    @property
    def topic_page(self) -> Path:
        """<root>/<topic>/<topic>.md: the page that links the article."""
        return Path(self.request.root) / self.topic / f"{self.topic}.md"

    def path_of(self, relative: str) -> Path:
        """A path inside the article folder, made absolute."""
        return self.folder / relative

    def materials_path(self, section: Section) -> Path:
        """research/<nn>_<slug>.json: where a section's research job writes its materials."""
        return self.path_of(f"{RESEARCH}/{section.nn}_{section.slug}.json")

    def structured(self, structure: ArticleStructure, spend: Spend) -> "Article":
        """The run with the structure job's outline, the request's name and topic winning."""
        return self.model_copy(update={"structure": structure, "spend": self.spend + spend})

    def outcome(self, indexed: Indexed, written: Written) -> ArticleOutcome:
        """What the workflow returns."""
        return ArticleOutcome(
            folder=str(self.folder),
            index_path=indexed.index_path,
            article_path=written.article_path,
            notes_path=written.notes_path,
            words=written.words,
            structure=self.structure,
            materials=self.materials,
            spend=self.spend,
            added_sections=self.structure.added_sections(),
            notes_to_author=self.structure.notes_to_author,
        )
