"""The designer's plan is refused for a format that is not allowed, a number
or path used twice, a path that leaves the tutorial folder, or a chapter
whose own files are missing from its outputs."""

import pytest

from tutorial.contract import Chapter, Format, TutorialPlan
from tutorial.plan import (
    chapter_files,
    formatted_plan,
    outside_problem,
    plan_problems,
    relative_plan,
)

BOTH = [Format.md, Format.ipynb]


def _chapter(number: int, slug: str, **overrides: object) -> Chapter:
    values: dict[str, object] = {
        "number": number,
        "slug": slug,
        "title": slug.title(),
        "spec_path": f"specs/{number:02d}_{slug}.md",
        "formats": [Format.md],
        "outputs": [f"{number:02d}_{slug}.md"],
    }
    values.update(overrides)
    return Chapter.model_validate(values)


def _plan(*chapters: Chapter) -> TutorialPlan:
    return TutorialPlan(title="T", project=True, chapters=list(chapters))


def test_a_good_plan_has_no_problem() -> None:
    plan = _plan(
        _chapter(0, "setup"),
        _chapter(
            1,
            "explore",
            formats=BOTH,
            outputs=["01_explore.md", "01_explore.ipynb", "project/src/demo/ch01_load.py"],
        ),
    )

    assert plan_problems(plan, BOTH) == []


def test_an_empty_plan_is_refused() -> None:
    assert plan_problems(_plan(), BOTH) == ["the plan has no chapters"]


def test_a_format_not_allowed_is_refused() -> None:
    plan = _plan(_chapter(0, "setup", formats=[Format.ipynb], outputs=["00_setup.ipynb"]))

    assert plan_problems(plan, [Format.md]) == ["chapter 00: format ipynb is not allowed"]


def test_a_chapter_planned_in_a_forbidden_format_is_written_as_the_allowed_one() -> None:
    """The run that failed for real: the request allows md, the designer
    planned chapter 03 as a notebook. Code owns the format, so the chapter
    becomes md and the run goes on instead of failing after the specs and the
    project scaffold were paid for."""
    plan = _plan(
        _chapter(0, "setup"),
        _chapter(
            3,
            "browse",
            formats=[Format.ipynb],
            outputs=["03_browse.ipynb", "project/src/demo/ch03_browse.py"],
        ),
    )

    fixed = formatted_plan(plan, [Format.md])

    chapter = fixed.chapters[1]
    assert chapter.formats == [Format.md]
    assert chapter.outputs == ["03_browse.md", "project/src/demo/ch03_browse.py"]
    assert plan_problems(fixed, [Format.md]) == []


def test_only_the_allowed_formats_a_chapter_keeps_survive() -> None:
    """A chapter written as both, when the run allows one: the other format and
    its file go, the project file it also produces stays."""
    plan = _plan(
        _chapter(
            1,
            "explore",
            formats=BOTH,
            outputs=["01_explore.md", "01_explore.ipynb", "project/src/demo/ch01.py"],
        )
    )

    fixed = formatted_plan(plan, [Format.md])

    assert fixed.chapters[0].formats == [Format.md]
    assert fixed.chapters[0].outputs == ["01_explore.md", "project/src/demo/ch01.py"]
    assert plan_problems(fixed, [Format.md]) == []


def test_a_chapter_naming_no_allowed_format_falls_back_to_the_first() -> None:
    """A chapter with no format at all cannot be written; it gets the request's
    first format rather than stopping the run."""
    plan = _plan(_chapter(2, "panels", formats=[], outputs=[]))

    fixed = formatted_plan(plan, [Format.md, Format.ipynb])

    assert fixed.chapters[0].formats == [Format.md]
    assert fixed.chapters[0].outputs == ["02_panels.md"]
    assert "chapter 02: no format" not in plan_problems(fixed, BOTH)


def test_a_plan_already_inside_the_request_is_left_alone() -> None:
    plan = _plan(_chapter(0, "setup"), _chapter(1, "explore", formats=BOTH))

    fixed = formatted_plan(plan, BOTH)

    assert [item.formats for item in fixed.chapters] == [[Format.md], BOTH]
    assert fixed.chapters[1].outputs == ["01_explore.md", "01_explore.ipynb"]


def test_what_code_cannot_repair_still_stops_the_run() -> None:
    """Normalising the formats leaves the structural problems alone."""
    plan = _plan(_chapter(1, "one", formats=[Format.ipynb]), _chapter(1, "one"))

    fixed = formatted_plan(plan, [Format.md])

    assert fixed.chapters[0].formats == [Format.md]
    assert "chapter number '01' is used 2 times" in plan_problems(fixed, [Format.md])


def test_a_chapter_with_no_format_is_refused() -> None:
    plan = _plan(_chapter(0, "setup", formats=[], outputs=["00_setup.md"]))

    assert "chapter 00: no format" in plan_problems(plan, BOTH)


def test_a_duplicate_number_and_output_are_refused() -> None:
    plan = _plan(
        _chapter(1, "one", outputs=["01_one.md", "project/shared.py"]),
        _chapter(1, "two", outputs=["01_two.md", "project/shared.py"]),
    )

    problems = plan_problems(plan, BOTH)

    assert "chapter number '01' is used 2 times" in problems
    assert "output 'project/shared.py' is used 2 times" in problems


def test_a_duplicate_spec_path_is_refused() -> None:
    plan = _plan(_chapter(0, "a", spec_path="specs/x.md"), _chapter(1, "b", spec_path="specs/x.md"))

    assert "spec path 'specs/x.md' is used 2 times" in plan_problems(plan, BOTH)


@pytest.mark.parametrize("path", ["../escape.md", "/etc/passwd", "project/../../x.py", "", "."])
def test_an_output_outside_the_folder_is_refused(path: str) -> None:
    plan = _plan(_chapter(0, "setup", outputs=["00_setup.md", path]))
    problems = plan_problems(plan, BOTH)

    assert any("not a path inside the tutorial folder" in item for item in problems)


@pytest.mark.parametrize("path", ["../specs/00_setup.md", "notes/00_setup.md", "specs/00.txt"])
def test_a_spec_outside_specs_is_refused(path: str) -> None:
    plan = _plan(_chapter(0, "setup", spec_path=path))

    assert any(item.startswith("chapter 00: spec") for item in plan_problems(plan, BOTH))


@pytest.mark.parametrize("path", ["index.md", "plan.md", "specs/00_setup.md"])
def test_an_output_another_stage_writes_is_refused(path: str) -> None:
    plan = _plan(_chapter(0, "setup", outputs=["00_setup.md", path]))

    assert len(plan_problems(plan, BOTH)) >= 1


def test_the_chapter_file_of_every_format_must_be_an_output() -> None:
    chapter = _chapter(2, "charts", formats=BOTH, outputs=["02_charts.md"])

    assert chapter_files(chapter) == ["02_charts.md", "02_charts.ipynb"]
    assert plan_problems(_plan(chapter), BOTH) == ["chapter 02: outputs miss 02_charts.ipynb"]


def test_a_bad_slug_is_refused() -> None:
    plan = _plan(_chapter(0, "Set Up", outputs=["00_Set Up.md"]))

    assert any("slug" in item for item in plan_problems(plan, BOTH))


def test_a_plain_relative_path_stays_inside() -> None:
    assert outside_problem("project/src/demo/ch01.py") == ""


def test_absolute_paths_inside_the_folder_are_made_relative() -> None:
    folder = "/vault/tutorials/demo"
    plan = _plan(
        _chapter(
            0,
            "setup",
            spec_path=f"{folder}/specs/00_setup.md",
            outputs=[f"{folder}/00_setup.md", "project/src/demo/ch00.py"],
        )
    )
    chapter = relative_plan(plan, folder).chapters[0]

    assert chapter.spec_path == "specs/00_setup.md"
    assert chapter.outputs == ["00_setup.md", "project/src/demo/ch00.py"]
    assert plan_problems(relative_plan(plan, folder), BOTH) == []


@pytest.mark.parametrize(
    "path", ["/etc/passwd", "/vault/tutorials/demo", "/vault/tutorials/demo/../x.md"]
)
def test_absolute_paths_outside_the_folder_are_left_to_be_refused(path: str) -> None:
    plan = _plan(_chapter(0, "setup", outputs=["00_setup.md", path]))

    assert relative_plan(plan, "/vault/tutorials/demo").chapters[0].outputs[1] == path
