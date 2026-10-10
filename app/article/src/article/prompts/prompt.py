"""Every article prompt: one template per job, one function collecting the variables."""

from collections.abc import Sequence
from pathlib import Path
from string import Template

from factory_settings import vault

from article.contract import MaterialOutcome, Section, SectionKind
from article.run import ARTICLE, INDEX, NOTES, SKETCH, Article
from article.settings.load import settings

FOLDER = Path(__file__).parent


def prompt(
    name: str,
    article: Article,
    section: Section | None = None,
    materials: Sequence[MaterialOutcome] = (),
) -> str:
    """The template `name` (a job: structure, research, links, write) filled
    for this run, with the section a research job looks for and the
    materials the links job files."""
    return _rendered(FOLDER, name, values(article, section, materials))


def values(
    article: Article, section: Section | None = None, materials: Sequence[MaterialOutcome] = ()
) -> dict[str, object]:
    """Every variable any template names, every path absolute: the jobs
    never see this repo, only what their prompt says. The rules and the
    example are in the vault, whatever media folder the run lands under."""
    request = article.request
    cfg = settings.article
    return {
        "sketch": request.sketch,
        "date": request.date,
        "root": request.root,
        "vault": str(vault.workdir()),
        "knowledge_dir": str(vault.workdir() / "knowledge"),
        "rules": str(vault.workdir() / cfg.rules),
        "teaching_rules": str(vault.workdir() / cfg.teaching_rules),
        "example": str(vault.workdir() / cfg.example),
        "name_rule": _given("name", request.name),
        "topic_rule": _topic_rule(article),
        "topics": ", ".join(f"`{topic}`" for topic in article.topics) or "(none found)",
        "candidates_min": cfg.candidates_min,
        "candidates_max": cfg.candidates_max,
        "abstract_chars": cfg.abstract_chars,
        "title": article.structure.title,
        "reader": article.structure.reader,
        "outline": _outline(article.structure.sections),
        "sections_brief": _brief(article.structure.sections),
        "author_instructions": article.structure.author_instructions or "(none)",
        "notes_to_author": _lines(article.structure.notes_to_author),
        "folder": str(article.folder),
        "folder_name": article.folder.name,
        "sketch_path": str(article.path_of(SKETCH)),
        "index_path": str(article.path_of(INDEX)),
        "article_path": str(article.path_of(ARTICLE)),
        "notes_path": str(article.path_of(NOTES)),
        "media_index": str(article.media_index),
        "topic_page": str(article.topic_page),
        "nn": section.nn if section else "",
        "section_title": section.title if section else "",
        "kind": section.kind.value if section else "",
        "question": section.question if section else "",
        "points": _points(section.points if section else []),
        "notes": section.notes if section else "",
        "focus": _focus(section, cfg.candidates_min, cfg.candidates_max) if section else "",
        "materials_path": str(article.materials_path(section)) if section else "",
        "materials_table": _materials_table(materials),
    }


def _given(field: str, value: str) -> str:
    """The sentence that pins a field the author already chose; empty when the job picks it."""
    return f"The author chose `{value}`: state exactly that." if value else ""


def _topic_rule(article: Article) -> str:
    """The sentence that pins the topic the author chose: as it is when the
    folder exists, with the new folder's title and description when not."""
    chosen = article.request.topic
    if not chosen:
        return ""
    if article.topics and chosen not in article.topics:
        return (
            f"The author chose `{chosen}`, a topic that does not exist yet: state exactly "
            "that and fill `topic_title` and `topic_desc` for it."
        )
    return _given("topic", chosen)


def _outline(sections: list[Section]) -> str:
    """One bullet per section in reading order, a subsection indented under its parent."""
    return (
        "\n".join(
            f"{'  ' if section.parent else ''}- {section.nn} {section.title}: {section.question}"
            for section in sections
        )
        or "- (none)"
    )


def _brief(sections: list[Section]) -> str:
    """The writer's view of every section: its heading line, kind, the
    author's notes verbatim and its points."""
    parts = []
    for section in sections:
        head = f"{'#### ' if section.parent else '### '}{section.nn} {section.title}"
        kind = f"kind: {section.kind.value}"
        if section.added:
            kind += " (added: not in the sketch)"
        if section.pointer_to:
            kind += f"; pointer_to: `{section.pointer_to}`"
        if section.extend:
            kind += "; extend: the author's list is a direction, complete it"
        notes = section.notes.strip() or "(none)"
        parts.append(
            f"{head}\n{kind}; question: {section.question}\n\n"
            f"The author's notes:\n\n<notes>\n{notes}\n</notes>\n\n"
            f"Points:\n{_points(section.points)}"
        )
    return "\n\n".join(parts) or "(none)"


FOCUS: dict[SectionKind | str, str] = {
    SectionKind.explain: (
        "The author already wrote this section: the notes above are its text. "
        "Find between {low} and {high} materials that are the best references for "
        "what the author says: the primary source of each claim, a reader can follow "
        "them further. Look for nothing the notes do not say; the writer adds no claims."
    ),
    "extend": (
        "The author marked this section as a direction, not the full set: besides "
        "references for what the notes say, find between {low} and {high} materials "
        "that show what the list is missing (items, approaches, counter-examples), so "
        "the writer can complete it."
    ),
    SectionKind.research: (
        "Find between {low} and {high} materials that back, refute or explain these "
        "points with evidence (numbers, experiments, primary sources)."
    ),
    SectionKind.pointer: (
        "This section only points at an existing article: write an empty materials file."
    ),
}


def _focus(section: Section, low: int, high: int) -> str:
    """What this section's research looks for, by its kind; a section the
    author asked to extend also looks for what its list is missing."""
    text = FOCUS[section.kind].format(low=low, high=high)
    if section.extend and section.kind != SectionKind.pointer:
        text += " " + FOCUS["extend"].format(low=low, high=high)
    return text


def _lines(items: list[str]) -> str:
    """One `- item` line per item; `(none)` when there are none."""
    return "\n".join(f"- {item}" for item in items) or "(none)"


def _points(points: list[str]) -> str:
    """One indented `- point` line per point."""
    return "\n".join(f"  - {point}" for point in points) or "  - (none)"


def _materials_table(materials: Sequence[MaterialOutcome]) -> str:
    """One `| key | sections | title | url | status | path or reason |` row per material."""
    rows = [
        f"| {item.key} | {', '.join(item.sections)} | {item.title} | {item.url} | "
        f"{item.status.value} | {item.path or item.reason} |"
        for item in materials
    ]
    return "\n".join(
        ["| key | sections | title | url | status | path or reason |", "|---|---|---|---|---|---|"]
        + rows
    )


def _rendered(folder: Path, name: str, values: dict[str, object]) -> str:
    """The template `name.md` in `folder` with `values` filled in."""
    text = (folder / f"{name}.md").read_text(encoding="utf-8")
    return Template(text).substitute(values)
