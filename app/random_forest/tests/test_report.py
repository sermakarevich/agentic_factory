"""answers.json, result.json and report.md are pure functions of the forest;
saving them into the output folder writes all three and returns the outcome.
The report carries the task, the size line, the full table (cells escaped),
the items by decision in order, then wordings, failures, checkers, notes,
spend."""

import json
from pathlib import Path

from random_forest.contract import (
    Answer,
    Checker,
    CheckerVote,
    Decision,
    Finding,
    Importance,
    Item,
    MergedItem,
    RandomForestRequest,
    Spend,
    Tree,
    WhyRare,
    model_of,
)
from random_forest.forest import Forest
from random_forest.report import answers_json, report_md, result_json, save_answers, save_report


def _tree(label: str, wording: int = 1, execution: int = 1) -> Tree:
    """One tree on the model `claude:<label>`."""
    return Tree(model=model_of(f"claude:{label}"), wording=wording, execution=execution)


def _item(
    item_id: str,
    title: str,
    *,
    trees: int,
    by_model: dict[str, int],
    rare: bool,
    decision: Decision,
    votes: list[CheckerVote] | None = None,
    where: str = "auth.py:10",
    by_importance: dict[Importance, int] | None = None,
) -> MergedItem:
    """One merged item with the given counts and decision."""
    return MergedItem(
        id=item_id,
        title=title,
        detail=f"detail of {item_id}",
        where=where,
        members=["f1"],
        trees=trees,
        share=trees / 3,
        by_model=by_model,
        by_wording={1: trees},
        by_importance=by_importance
        or {Importance.critical: trees, Importance.important: 0, Importance.minor: 0},
        rare=rare,
        votes=votes or [],
        decision=decision,
    )


def _forest(output_dir: str = "/out") -> Forest:
    """A finished run: 2 models x 2 wordings x 1 execution, 3 answered, 1 failed."""
    request = RandomForestRequest(
        prompt="Find the bugs in auth.py",
        models=["claude:alpha", "claude:beta"],
        variations=2,
        executions=1,
        workdir="/work",
        output_dir=output_dir,
    )
    answers = [
        Answer(
            tree=_tree("alpha", 1),
            items=[Item(title="bad | pipe\ntitle", detail="d1", importance=Importance.critical)],
            spend=Spend(cost_usd=1.0, jobs=1),
        ),
        Answer(
            tree=_tree("alpha", 2),
            items=[Item(title="two", detail="d2", importance=Importance.important)],
            spend=Spend(jobs=1),
        ),
        Answer(
            tree=_tree("beta", 1),
            items=[Item(title="three", detail="d3", importance=Importance.minor)],
            spend=Spend(jobs=1),
        ),
        Answer(tree=_tree("beta", 2), failure="the tree crashed", spend=Spend(jobs=1, unknown=1)),
    ]
    items = [
        _item(
            "I01",
            "bad | pipe\ntitle",
            trees=3,
            by_model={"alpha": 2, "beta": 1},
            rare=False,
            decision=Decision.common,
            by_importance={Importance.critical: 2, Importance.important: 1, Importance.minor: 0},
        ),
        _item(
            "I02",
            "kept rare",
            trees=1,
            by_model={"alpha": 1, "beta": 0},
            rare=True,
            decision=Decision.kept,
            votes=[
                CheckerVote(
                    model="alpha",
                    keep=True,
                    why=WhyRare.valuable,
                    importance=Importance.critical,
                    reason="checked auth.py",
                ),
                CheckerVote(
                    model="beta",
                    keep=False,
                    why=WhyRare.duplicate,
                    duplicate_of="I01",
                    reason="seen on login",
                ),
            ],
        ),
        _item(
            "I03",
            "disputed rare",
            trees=1,
            by_model={"alpha": 0, "beta": 1},
            rare=True,
            decision=Decision.disputed,
        ),
        _item(
            "I04",
            "dropped rare",
            trees=1,
            by_model={"alpha": 1, "beta": 0},
            rare=True,
            decision=Decision.dropped,
            votes=[
                CheckerVote(model="beta", keep=False, why=WhyRare.wrong, reason="no such code"),
                CheckerVote(
                    model="alpha",
                    keep=True,
                    why=WhyRare.wrong,
                    reason="looked right to me",
                    ignored="keep is only with valuable",
                ),
            ],
        ),
    ]
    return Forest(
        request=request,
        wordings=["Find the bugs in auth.py", "List every bug in auth.py"],
        answers=answers,
        findings=[
            Finding(
                id="f1",
                tree=_tree("alpha"),
                item=Item(title="bad | pipe\ntitle", detail="d1", importance=Importance.critical),
            )
        ],
        notes=["Dropped invented finding f99 from group 'A'."],
        items=items,
        checkers=[
            Checker(model="alpha", missing=["I03"], spend=Spend(cost_usd=0.5, jobs=1)),
            Checker(model="beta", failure="the checker crashed", spend=Spend(jobs=1, unknown=1)),
        ],
        llm_spend=Spend(cost_usd=2.0, jobs=2, cache_read_tokens=7, cache_write_tokens=3),
    )


def test_answers_json_carries_the_answers_and_their_failures() -> None:
    payload = json.loads(answers_json(_forest()))

    assert payload["request"]["prompt"] == "Find the bugs in auth.py"
    assert payload["wordings"] == ["Find the bugs in auth.py", "List every bug in auth.py"]
    assert len(payload["answers"]) == 4
    assert payload["answers"][3]["failure"] == "the tree crashed"
    assert payload["answers"][0]["items"][0]["title"] == "bad | pipe\ntitle"


def test_result_json_carries_everything() -> None:
    payload = json.loads(result_json(_forest()))

    assert payload["notes"] == ["Dropped invented finding f99 from group 'A'."]
    assert payload["llm_spend"]["cost_usd"] == 2.0
    # spend is the total over everything; decisions and failed_trees ride along
    assert payload["spend"]["cost_usd"] == 3.5
    assert payload["decisions"] == {"common": 1, "kept": 1, "disputed": 1, "dropped": 1}
    assert payload["failed_trees"] == 1
    assert [item["id"] for item in payload["items"]] == ["I01", "I02", "I03", "I04"]
    assert payload["items"][1]["decision"] == "kept"
    assert payload["items"][1]["votes"][0]["why"] == "valuable"
    assert payload["items"][1]["votes"][0]["importance"] == "critical"
    assert payload["items"][0]["by_importance"] == {"critical": 2, "important": 1, "minor": 0}
    assert payload["checkers"][1]["failure"] == "the checker crashed"
    # wording counts are keyed by number in Python, by string in JSON
    assert payload["items"][0]["by_wording"] == {"1": 3}


def test_the_report_opening_the_size_line_and_the_table() -> None:
    text = report_md(_forest())

    assert "Find the bugs in auth.py" in text
    assert "2 models x 2 wordings x 1 executions = 4 trees, 3 answered" in text
    assert "| id | title | importance | trees | alpha | beta | decision |" in text
    # the pipe and newline in the title are escaped so the table holds
    assert "| I01 | bad \\| pipe title | 2C 1I 0M | 3 of 3 | 2 of 2 | 1 of 1 | common |" in text
    assert "| I02 | kept rare | 1C 0I 0M | 1 of 3 | 1 of 2 | 0 of 1 | kept |" in text


def test_the_item_sections_come_in_order_with_votes_and_counts() -> None:
    text = report_md(_forest())

    positions = [
        text.index("## Common"),
        text.index("## Rare, kept"),
        text.index("## Disputed: you decide"),
        text.index("## Rare, dropped"),
    ]
    assert positions == sorted(positions)
    assert "### I01 bad | pipe" in text
    assert "detail of I02" in text
    assert "where: auth.py:10" in text
    assert "- importance: 2 critical, 1 important, 0 minor" in text
    assert "- trees: 1 of 3" in text
    assert "alpha 1 of 2" in text
    assert "wording 1 1 of 2" in text
    assert "vote alpha: keep (valuable, critical): checked auth.py" in text
    assert "vote beta: drop (wrong): no such code" in text
    assert "vote beta: drop (duplicate): seen on login (duplicate of I01)" in text
    assert "vote alpha: keep (wrong): looked right to me" in text
    assert "(not counted: keep is only with valuable)" in text


def test_empty_item_sections_are_left_out() -> None:
    forest = _forest()
    forest.items = forest.items[:1]

    text = report_md(forest)

    assert "## Common" in text
    assert "## Rare, kept" not in text
    assert "## Disputed: you decide" not in text
    assert "## Rare, dropped" not in text


def test_the_report_ends_with_wordings_failures_checkers_notes_and_spend() -> None:
    text = report_md(_forest())

    positions = [
        text.index("## Wordings"),
        text.index("## Failed trees"),
        text.index("## Checkers"),
        text.index("## Notes"),
        text.index("## Spend"),
    ]
    assert positions == sorted(positions)
    assert "2. List every bug in auth.py" in text
    assert "tree/beta/w2/e1: the tree crashed" in text
    assert "beta: the checker crashed" in text
    assert "Dropped invented finding f99 from group 'A'." in text
    # total = rephrase/merge 2.0 + trees 1.0 + checkers 0.5
    assert "total: cost_usd=3.5" in text
    assert "rephrase and merge calls: cost_usd=2" in text
    assert "cache_read_tokens=7" in text
    assert "cache_write_tokens=3" in text


def test_a_checker_that_stayed_silent_on_items_says_so() -> None:
    text = report_md(_forest())

    assert "alpha: ok; no vote on I03" in text


def test_the_report_says_where_each_worker_record_is() -> None:
    text = report_md(_forest())

    assert "Each worker's prompt, answer and own report are in `workers/`." in text


def test_save_answers_writes_answers_json_and_returns_its_path(tmp_path: Path) -> None:
    forest = _forest(output_dir=str(tmp_path / "out"))

    path = save_answers(forest)

    assert path == str(tmp_path / "out" / "answers.json")
    assert json.loads(Path(path).read_text(encoding="utf-8"))["wordings"]


def test_save_report_writes_all_three_files_and_returns_the_outcome(tmp_path: Path) -> None:
    forest = _forest(output_dir=str(tmp_path / "out"))

    outcome = save_report(forest)

    folder = tmp_path / "out"
    for name in ("answers.json", "result.json", "report.md"):
        assert (folder / name).is_file(), name
    assert outcome.output_dir == str(folder)
    assert outcome.report_path == str(folder / "report.md")
    assert outcome.result_path == str(folder / "result.json")
    assert (outcome.trees, outcome.failed_trees) == (4, 1)
    assert outcome.decisions == {
        Decision.common: 1,
        Decision.kept: 1,
        Decision.disputed: 1,
        Decision.dropped: 1,
    }
    assert outcome.spend.cost_usd == 3.5
    assert "Find the bugs in auth.py" in (folder / "report.md").read_text(encoding="utf-8")
    assert json.loads((folder / "result.json").read_text(encoding="utf-8"))["items"]
