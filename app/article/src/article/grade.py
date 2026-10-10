"""The grading: the judge step's two questions about one material for one
section, their answers turned into a grade, and the best graded materials
kept per section."""

from copy import deepcopy
from typing import Any

from article.contract import Material, Section, SectionKind

QUESTIONS: dict[str, dict[str, Any]] = {
    "relevance": {
        "kind": "score",
        "question": "How much does this material help write the section '{title}', which "
        "answers: {question}?",
        "levels": ["irrelevant", "tangential", "relevant", "central"],
    },
    "authority": {
        "kind": "choice",
        "question": "How authoritative is the origin of this material?",
        "options": dict.fromkeys(
            ["peer-reviewed", "recognised-lab-or-author", "established-blog", "unknown"]
        ),
    },
}

AUTHORITY_ORDER = ["peer-reviewed", "recognised-lab-or-author", "established-blog", "unknown"]


def judge_questions(section: Section) -> dict[str, dict[str, Any]]:
    """The two questions with the section's title and question in the relevance one."""
    questions = deepcopy(QUESTIONS)
    relevance = questions["relevance"]
    relevance["question"] = relevance["question"].format(
        title=section.title, question=section.question
    )
    return questions


def judge_state(material: Material, section: Section) -> dict[str, Any]:
    """What the judge reads: the material, and the section with its points."""
    return {
        "section": {"title": section.title, "question": section.question, "points": section.points},
        "material": material.model_dump(include={"url", "title", "kind", "abstract", "origin"}),
    }


def graded(material: Material, answers: dict[str, float | str]) -> Material:
    """The material with its answers: the relevance level index as 0-1, the authority as picked."""
    top_level = len(QUESTIONS["relevance"]["levels"]) - 1
    return material.model_copy(
        update={
            "relevance": float(answers["relevance"]) / top_level,
            "authority": str(answers["authority"]),
        }
    )


def materials_kept(section: Section, per_research: int, per_explain: int) -> int:
    """How many materials a section keeps: a research section its full count,
    an explain section at most `per_explain` (the author's notes are the
    text), a pointer section none."""
    if section.kind == SectionKind.pointer:
        return 0
    if section.kind == SectionKind.explain:
        return min(per_research, per_explain)
    return per_research


def kept(materials: list[Material], per_section: int, min_relevance: float) -> list[Material]:
    """The best `per_section` graded materials at or above `min_relevance`:
    relevance desc, then authority order, then KB entries before web ones."""
    relevant = [item for item in materials if _relevance(item) >= min_relevance]
    return sorted(relevant, key=order_key)[:per_section]


def order_key(material: Material) -> tuple[float, int, int]:
    """Relevance desc, then authority order, then a KB entry first."""
    return (
        -_relevance(material),
        _position(AUTHORITY_ORDER, material.authority),
        0 if material.origin else 1,
    )


def _relevance(material: Material) -> float:
    """The graded relevance; an ungraded material is a mistake of the caller."""
    if material.relevance is None:
        raise ValueError(f"{material.url or material.origin} was never graded")
    return material.relevance


def _position(order: list[str], label: str) -> int:
    """Where the label sits in the order; unknown labels go last."""
    return order.index(label) if label in order else len(order)
