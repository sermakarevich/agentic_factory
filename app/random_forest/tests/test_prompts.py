"""Every template renders from the state it is given with no placeholder
left; a `$` in the task survives verbatim (values are never re-parsed); the
checker is never told which model returned an item."""

import pytest

from random_forest.contract import (
    Answer,
    Decision,
    Finding,
    Importance,
    Item,
    MergedItem,
    RandomForestRequest,
)
from random_forest.forest import Forest, trees_of
from random_forest.merge import findings_of
from random_forest.prompts.prompt import (
    FOLDER,
    check_prompt,
    merge_prompt,
    rephrase_prompt,
    tree_prompt,
)

NAMES = sorted(path.stem for path in FOLDER.glob("*.md"))


def _request(prompt: str = "Find the bugs in auth.py") -> RandomForestRequest:
    """A valid request with two models on `/work`, writing to `/out`."""
    return RandomForestRequest(
        prompt=prompt,
        models=["claude:alpha", "claude:beta"],
        variations=3,
        executions=1,
        workdir="/work",
        output_dir="/out",
    )


def _forest(prompt: str = "Find the bugs in auth.py") -> Forest:
    """A forest: one common item and one rare item over four answered trees."""
    request = _request(prompt)
    trees = trees_of(request)
    answers = [
        Answer(
            tree=trees[0],
            items=[
                Item(
                    title="Crash on login",
                    detail="token is None",
                    where="auth.py:10",
                    importance=Importance.critical,
                )
            ],
        ),
        Answer(
            tree=trees[1],
            items=[
                Item(
                    title="Crash on login",
                    detail="token is None",
                    where="auth.py:10",
                    importance=Importance.critical,
                )
            ],
        ),
        Answer(
            tree=trees[2],
            items=[
                Item(
                    title="Crash on login",
                    detail="token is None",
                    where="auth.py:10",
                    importance=Importance.important,
                )
            ],
        ),
        Answer(
            tree=trees[3],
            items=[
                Item(
                    title="Rare leak",
                    detail="a session token in the log",
                    where="auth.py:42",
                    importance=Importance.critical,
                )
            ],
        ),
    ]
    findings = findings_of(answers)
    assert isinstance(findings, list)
    items = [
        MergedItem(
            id="I01",
            title="Crash on login",
            detail="token is None",
            where="auth.py:10",
            members=["f1", "f2", "f3"],
            trees=3,
            share=0.75,
            by_model={"alpha": 2, "beta": 1},
            by_wording={1: 2, 2: 1},
            rare=False,
            decision=Decision.common,
        ),
        MergedItem(
            id="I02",
            title="Rare leak",
            detail="a session token in the log",
            where="auth.py:42",
            members=["f4"],
            trees=1,
            share=0.25,
            by_model={"alpha": 0, "beta": 1},
            by_wording={1: 0, 2: 1},
            rare=True,
            decision=Decision.disputed,
        ),
    ]
    return Forest(
        request=request,
        wordings=[prompt, "second wording", "third wording"],
        answers=answers,
        findings=findings,
        items=items,
    )


def test_every_job_has_a_template() -> None:
    assert NAMES == ["check", "merge", "rephrase", "tree"]


def test_every_template_renders_with_no_placeholder_left() -> None:
    forest = _forest()
    texts = [
        rephrase_prompt(forest.request),
        tree_prompt("Find the bugs in auth.py"),
        merge_prompt(forest, ["f4 is missing from every group"]),
        check_prompt(forest),
    ]

    assert all("$" not in text for text in texts)


@pytest.mark.parametrize("prompt", ["check $HOME and ${x} everywhere", "use $5 and $$"])
def test_a_dollar_in_the_task_survives_verbatim(prompt: str) -> None:
    forest = _forest(prompt)

    assert prompt in rephrase_prompt(forest.request)
    assert prompt in tree_prompt(prompt)
    assert prompt in merge_prompt(forest, [])
    assert prompt in check_prompt(forest)


def test_the_rephraser_gets_the_task_and_the_count() -> None:
    text = rephrase_prompt(_request())

    assert "Make 2 light rewrites" in text
    assert "Find the bugs in auth.py" in text
    assert "Never answer" in text
    assert "names, paths, numbers" in text


def test_a_tree_gets_its_wording_and_the_read_only_rules() -> None:
    text = tree_prompt("List the risks in plan.md")

    assert "List the risks in plan.md" in text
    assert "Change no file" in text
    assert "leave\nnothing behind" in text
    assert "make no external or repository changes" in text
    assert "ask nobody" in text
    assert "Do not look for earlier answers" in text
    assert "`detail`" in text and "`where`" in text and "`importance`" in text
    assert "`critical`" in text and "`important`" in text and "`minor`" in text
    assert "An empty list is a valid answer" in text


def test_the_merger_gets_the_findings_on_one_line_each_and_the_problems() -> None:
    forest = _forest()
    text = merge_prompt(forest, ["f4 is missing from every group", "group 'X' is empty"])

    assert "[f1] Crash on login | auth.py:10 | token is None" in text
    assert "[f4] Rare leak | auth.py:42 | a session token in the log" in text
    assert "same subject or place but a different point" in text
    assert "When you are unsure, keep them apart" in text
    assert "f4 is missing from every group" in text
    assert "group 'X' is empty" in text


def test_the_merger_first_try_has_no_problems() -> None:
    text = merge_prompt(_forest(), [])

    assert "f4 is missing" not in text


def test_the_checker_gets_the_rare_items_and_never_a_model_name() -> None:
    text = check_prompt(_forest())

    assert "[I02] Rare leak" in text
    assert "returned by 1 of 4 trees" in text
    assert "a session token in the log" in text
    assert "auth.py:42" in text
    assert "- [I01] Crash on login (auth.py:10)" in text
    assert "valuable" in text and "out_of_scope" in text and "duplicate" in text and "weak" in text
    assert "State `votes`, one per rare item:" in text
    assert "only with `why` `valuable`" in text
    assert "one of the other four" in text
    assert "`importance`" in text
    assert "item listed above this one" in text
    assert "never call the first a duplicate of the second" in text
    assert "`duplicate_of`" in text
    assert "Being rare is not evidence against an item" in text
    assert "change no\nfile" in text
    assert "leave nothing" in text
    # the checker must not know which model returned an item
    assert "alpha" not in text
    assert "beta" not in text
    assert "by_model" not in text
    assert "by_importance" not in text


def test_a_common_item_without_where_has_no_brackets() -> None:
    forest = _forest()
    forest.items[0].where = ""

    text = check_prompt(forest)

    assert "- [I01] Crash on login\n" in text


def test_a_checker_batch_includes_earlier_rare_items_only_as_context() -> None:
    forest = _forest()
    second_rare = forest.items[1].model_copy(
        update={
            "id": "I03",
            "title": "Second rare",
            "detail": "second rare detail",
            "members": [],
        }
    )
    forest.items.append(second_rare)

    text = check_prompt(forest, rare_items=[second_rare], earlier_rare_items=[forest.items[1]])

    assert "[I03] Second rare" in text
    assert "second rare detail" in text
    # earlier rare item appears as a one-line duplicate target, not a full rare block
    assert "- [I02] Rare leak (auth.py:42)" in text
    assert "a session token in the log" not in text


def test_a_rare_item_shows_every_differing_version_and_no_model() -> None:
    forest = _forest()
    tree = forest.findings[0].tree
    forest.findings = [
        *forest.findings,
        Finding(
            id="f5",
            tree=tree,
            item=Item(
                title="Rare leak",
                detail="token seen in the hallway log",
                where="auth.py:99",
                importance=Importance.important,
            ),
        ),
        Finding(
            id="f6",
            tree=tree,
            item=Item(
                title="Rare leak",
                detail="token seen in the hallway log",
                where="auth.py:99",
                importance=Importance.important,
            ),
        ),
        Finding(
            id="f7",
            tree=tree,
            item=Item(
                title="Rare leak",
                detail="a session token in the log",
                where="auth.py:42",
                importance=Importance.critical,
            ),
        ),
    ]
    forest.items[1].members = ["f4", "f5", "f6", "f7"]

    text = check_prompt(forest)

    assert "also reported as:" in text
    # f5's version, once (f6 says the same), and f7's version is the item's
    # own, so it is not repeated
    assert text.count("auth.py:99 | token seen in the hallway log") == 1
    assert "token seen in the hallway log" in text
    assert "alpha" not in text and "beta" not in text


def test_findings_are_named_in_the_prompt_forest() -> None:
    forest = _forest()

    assert [finding.id for finding in forest.findings] == ["f1", "f2", "f3", "f4"]
    assert isinstance(forest.findings[0], Finding)
