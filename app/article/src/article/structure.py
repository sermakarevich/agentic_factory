"""Whether the structure job's outline can be researched: every rule a
structure must meet before any research job starts. A section made from the
author's notes (explain, pointer) must carry them; an added section has no
author's notes, so it can only be researched."""

from collections import Counter
from collections.abc import Sequence

from article.contract import ArticleStructure, SectionKind, name_problem, topic_problem


def structure_problems(structure: ArticleStructure, topics: Sequence[str] = ()) -> list[str]:
    """Every reason the structure cannot be researched; empty when it can.
    `topics` are the research_topics folders that exist: given, a topic that
    is not one of them needs its `topic_desc`, so the workflow can create it."""
    if not structure.sections:
        return ["the structure has no sections"]
    numbers = [section.nn for section in structure.sections]
    return [
        *([name_problem(structure.name)] if name_problem(structure.name) else []),
        *([topic_problem(structure.topic)] if topic_problem(structure.topic) else []),
        *_new_topic_without_desc(structure, topics),
        *_repeated("section nn", numbers),
        *_repeated("section slug", [section.slug for section in structure.sections]),
        *(
            f"section {section.nn}: slug: {name_problem(section.slug)}"
            for section in structure.sections
            if name_problem(section.slug)
        ),
        *(
            f"section {section.nn}: parent {section.parent!r} is no section"
            for section in structure.sections
            if section.parent and (section.parent not in numbers or section.parent == section.nn)
        ),
        *(
            f"section {section.nn}: no points"
            for section in structure.sections
            if not section.points and section.kind != SectionKind.pointer
        ),
        *(
            f"section {section.nn}: a {section.kind.value} section with no author notes"
            for section in structure.sections
            if section.kind != SectionKind.research and not section.notes.strip()
        ),
        *(
            f"section {section.nn}: an added section cannot be {section.kind.value}"
            for section in structure.sections
            if section.added and section.kind != SectionKind.research
        ),
    ]


def _repeated(what: str, values: list[str]) -> list[str]:
    """One problem per value named more than once."""
    return [
        f"{what} {value!r} is used {count} times"
        for value, count in Counter(values).items()
        if count > 1
    ]


def _new_topic_without_desc(structure: ArticleStructure, topics: Sequence[str]) -> list[str]:
    """The topic is none of the folders that exist (when they are known) and
    the structure gives no description to create it with."""
    if not topics or structure.topic in topics or structure.topic_desc.strip():
        return []
    return [
        f"topic {structure.topic!r} is no research_topics folder (existing: "
        f"{', '.join(topics)}) and topic_desc is empty, so it cannot be created"
    ]
