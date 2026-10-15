"""Whether the designer's plan can be built: every rule a chapter list must
meet before any writer starts, as plain checks over the paths it names."""

from collections import Counter
from pathlib import PurePosixPath

from tutorial.contract import Chapter, Format, TutorialPlan, name_problem

SPECS = "specs"  # the folder the designer writes the chapter specs into
RESERVED = ("index.md", "plan.md")  # the files the finish job and the designer write


def relative_plan(plan: TutorialPlan, folder: str) -> TutorialPlan:
    """The plan with every absolute path that sits inside `folder` made
    relative to it: a designer that names `<folder>/specs/01_x.md` means
    `specs/01_x.md`. Any other path is left for `plan_problems` to judge."""
    chapters = [
        chapter.model_copy(
            update={
                "spec_path": _relative(chapter.spec_path, folder),
                "outputs": [_relative(path, folder) for path in chapter.outputs],
            }
        )
        for chapter in plan.chapters
    ]
    return plan.model_copy(update={"chapters": chapters})


def plan_problems(plan: TutorialPlan, allowed: list[Format]) -> list[str]:
    """Every reason the plan cannot be built; empty when it can."""
    if not plan.chapters:
        return ["the plan has no chapters"]
    return [
        *_repeated("chapter number", [f"{item.number:02d}" for item in plan.chapters]),
        *_repeated("chapter slug", [item.slug for item in plan.chapters]),
        *_repeated("spec path", [item.spec_path for item in plan.chapters]),
        *_repeated("output", [path for item in plan.chapters for path in item.outputs]),
        *(problem for item in plan.chapters for problem in chapter_problems(item, allowed)),
    ]


def formatted_plan(plan: TutorialPlan, allowed: list[Format]) -> TutorialPlan:
    """The plan with every chapter written in a format the request allows.

    The allowed formats are known before the job starts, so code owns this
    field: the designer only proposes. A chapter planned as a notebook while
    the run allows `md` alone is corrected here — the chapter and its own file
    list both — instead of failing the run after the specs and the project
    scaffold are already paid for. The writer is told to write exactly the
    files in `outputs`, so rewriting that list is what carries the format on.

    `allowed` holds at least one format; the request refuses an empty list.
    """
    return plan.model_copy(
        update={"chapters": [_formatted_chapter(item, allowed) for item in plan.chapters]}
    )


def _formatted_chapter(chapter: Chapter, allowed: list[Format]) -> Chapter:
    """One chapter: its allowed formats, and its own files following them.
    Files another stage or the project owns are left where they are."""
    formats = _kept_formats(chapter.formats, allowed)
    own = set(chapter_files(chapter))
    others = [path for path in chapter.outputs if path not in own]
    return chapter.model_copy(
        update={"formats": formats, "outputs": [*_own_files(chapter, formats), *others]}
    )


def _kept_formats(formats: list[Format], allowed: list[Format]) -> list[Format]:
    """The chapter's formats the request allows, each once, in its own order;
    the request's first format when the chapter named none that is."""
    kept = [item for item in dict.fromkeys(formats) if item in allowed]
    return kept or [allowed[0]]


def chapter_problems(chapter: Chapter, allowed: list[Format]) -> list[str]:
    """Every reason one chapter cannot be written as planned."""
    label = f"chapter {chapter.label}"
    slug = name_problem(chapter.slug)
    return [
        *([f"{label}: slug: {slug}"] if slug else []),
        *_format_problems(label, chapter.formats, allowed),
        *_spec_problems(label, chapter.spec_path),
        *(f"{label}: {problem}" for path in chapter.outputs for problem in _output_problems(path)),
        *(
            f"{label}: outputs miss {file}"
            for file in chapter_files(chapter)
            if file not in chapter.outputs
        ),
    ]


def chapter_files(chapter: Chapter) -> list[str]:
    """`NN_<slug>.md`, `NN_<slug>.ipynb`: the chapter's own files, one per format."""
    return _own_files(chapter, chapter.formats)


def _own_files(chapter: Chapter, formats: list[Format]) -> list[str]:
    """`NN_<slug>.<format>` for each of `formats`: the chapter's own files."""
    return [f"{chapter.label}_{chapter.slug}.{item.value}" for item in formats]


def outside_problem(path: str) -> str:
    """Why `path` would land outside the tutorial folder; empty when it stays inside."""
    parts = PurePosixPath(path).parts
    if not parts or path.startswith("/") or ".." in parts or parts == (".",):
        return f"{path!r} is not a path inside the tutorial folder"
    return ""


def _format_problems(label: str, formats: list[Format], allowed: list[Format]) -> list[str]:
    """A chapter has at least one format, each allowed and named once."""
    if not formats:
        return [f"{label}: no format"]
    unknown = [item.value for item in formats if item not in allowed]
    problems = [f"{label}: format {value} is not allowed" for value in unknown]
    if len(set(formats)) != len(formats):
        problems.append(f"{label}: a format named twice")
    return problems


def _spec_problems(label: str, path: str) -> list[str]:
    """The spec sits inside, under specs/, as a .md file."""
    outside = outside_problem(path)
    if outside:
        return [f"{label}: spec {outside}"]
    spec = PurePosixPath(path)
    if spec.parts[0] != SPECS or spec.suffix != ".md":
        return [f"{label}: spec {path!r} is not a specs/*.md file"]
    return []


def _output_problems(path: str) -> list[str]:
    """An output sits inside, not among the specs, and is no file another stage writes."""
    outside = outside_problem(path)
    if outside:
        return [f"output {outside}"]
    if PurePosixPath(path).parts[0] == SPECS:
        return [f"output {path!r} is under specs/, which the designer owns"]
    if path in RESERVED:
        return [f"output {path!r} is written by another stage"]
    return []


def _relative(path: str, folder: str) -> str:
    """`path` relative to `folder` when it is absolute and inside it; else as given."""
    candidate, base = PurePosixPath(path), PurePosixPath(folder)
    if not candidate.is_absolute() or ".." in candidate.parts or candidate == base:
        return path
    return str(candidate.relative_to(base)) if candidate.is_relative_to(base) else path


def _repeated(what: str, values: list[str]) -> list[str]:
    """One problem per value named more than once."""
    return [
        f"{what} {value!r} is used {count} times"
        for value, count in Counter(values).items()
        if count > 1
    ]
