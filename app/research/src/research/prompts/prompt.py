"""Every research prompt: one template per job, one function collecting the variables."""

import json
from pathlib import Path
from string import Template

from factory_settings import vault

from research.contract import Lens, PlannedSource, SourceOutcome, Subtopic
from research.ledger import UP_FROM_RUN, entry_link, ledger, origin_link
from research.run import Research
from research.settings.load import settings

FOLDER = Path(__file__).parent
UP_FROM_TOPICS = "../../../.."
UP_FROM_LENSES = "../../.."


def prompt(
    name: str, research: Research, subtopic: Subtopic | None = None, lens: Lens | None = None
) -> str:
    """The template `name` (a job: discover, assign, topic, digest, overview,
    agreements, disagreements, open_questions, lens, index) filled for this run."""
    return _rendered(FOLDER, name, values(research, subtopic, lens))


def values(
    research: Research, subtopic: Subtopic | None = None, lens: Lens | None = None
) -> dict[str, object]:
    """Every variable any template names. With a sub-topic the fresh sources
    and the resolution table are its own, else the whole run's. The links
    in the tables lead from the file the job writes: a sub-topic digest sits
    two folders below the run folder, a lens one, the rest in it."""
    request = research.request
    plan = research.plan
    per_source = settings.research
    fresh = research.fresh_of(subtopic) if subtopic else plan.fresh
    outcomes = research.outcomes_of(subtopic) if subtopic else research.sources
    up = UP_FROM_TOPICS if subtopic else UP_FROM_LENSES if lens else UP_FROM_RUN
    return {
        "topics": ", ".join(request.topics),
        "topic_slugs": " ".join(request.topics),
        "focus": request.focus,
        "topic": request.topic,
        "n_sources": request.n_sources,
        "lenses": ", ".join(request.lenses),
        "date_from": request.date_from,
        "kinds": ", ".join(request.kinds),
        "root": request.root,
        "topics_root": str(Path(request.root).parent),
        "target_dir": research.target_dir,
        "run": Path(research.target_dir).name,
        "research_dir": str(vault.research_dir()),
        "investment_dir": str(vault.investment_dir()),
        "topic_page": str(research.topic_page),
        "candidates_min": request.n_sources * per_source.candidates_per_source_min,
        "candidates_max": request.n_sources * per_source.candidates_per_source_max,
        "abstract_chars": per_source.abstract_chars,
        "ranked": json.dumps(research.ranked_rows()),
        "ledger": ledger(research),
        "source_table": _source_table(outcomes, request.root, up),
        "linked_table": _linked_table(plan.linked),
        "up": up,
        "fresh": json.dumps([source.model_dump() for source in fresh]),
        "linked": json.dumps([source.model_dump() for source in plan.linked]),
        "source_count": research.source_count,
        "date_range": research.date_range,
        "nn": subtopic.nn if subtopic else "",
        "subtopic": subtopic.subtopic if subtopic else "",
        "title": subtopic.title if subtopic else "",
        "source_keys": " ".join(subtopic.sources) if subtopic else "",
        "linked_origins": " ".join(subtopic.linked) if subtopic else "",
        "lens": lens.lens if lens else "",
        "audience": lens.audience if lens else "",
    }


def _source_table(outcomes: list[SourceOutcome], root: str, up: str) -> str:
    """One row per distilled source: its key, url, status (the reason where
    it was skipped), the folder it landed in and the link to it from the
    file the job writes."""
    rows = [
        f"| {number} | {item.key} | {item.url} | {_status_cell(item)} | {item.path} | "
        f"{entry_link(item.path, root, up) if item.path else ''} |"
        for number, item in enumerate(outcomes, start=1)
    ]
    header = "| # | key | url | status | folder | link |"
    return "\n".join([header, "|---|---|---|---|---|---|", *rows])


def _linked_table(linked: list[PlannedSource]) -> str:
    """One row per source already in the knowledge base: never re-distilled,
    linked where it is."""
    rows = [
        f"| {item.key} | {item.title} | {item.kind} | {item.subtopic} | {item.origin} | "
        f"{origin_link(item.origin)} |"
        for item in linked
    ]
    header = "| key | title | kind | sub-topic | origin | link |"
    return "\n".join([header, "|---|---|---|---|---|---|", *rows])


def _status_cell(outcome: SourceOutcome) -> str:
    """The status, with the reason when the source was skipped."""
    if outcome.reason:
        return f"{outcome.status.value}: {outcome.reason}"
    return outcome.status.value


def _rendered(folder: Path, name: str, values: dict[str, object]) -> str:
    """The template `name.md` in `folder` with `values` filled in."""
    text = (folder / f"{name}.md").read_text(encoding="utf-8")
    return Template(text).substitute(values)
