"""Findings are the answered trees' items named f1, f2, ... in order; a
grouping is clean only when every id is in exactly one group and no group
is empty; repairs fix each kind of problem in one plain sentence."""

from random_forest.contract import (
    Answer,
    Finding,
    Group,
    Grouping,
    Importance,
    Item,
    Tree,
    model_of,
)
from random_forest.merge import findings_of, grouping_problems, repaired


def _tree(label: str, wording: int = 1, execution: int = 1) -> Tree:
    """One tree on the model `claude:<label>`."""
    return Tree(model=model_of(f"claude:{label}"), wording=wording, execution=execution)


def _finding(finding_id: str, title: str = "A bug") -> Finding:
    """One finding on tree alpha w1 e1."""
    return Finding(
        id=finding_id,
        tree=_tree("alpha"),
        item=Item(title=title, detail="d", importance=Importance.important),
    )


FINDINGS = [_finding("f1", "First"), _finding("f2", "Second"), _finding("f3", "Third")]


def test_findings_of_names_every_answered_item_in_order() -> None:
    answers = [
        Answer(
            tree=_tree("alpha"),
            items=[
                Item(title="one", detail="d1", importance=Importance.critical),
                Item(title="two", detail="d2", where="a.py:1", importance=Importance.minor),
            ],
        ),
        Answer(
            tree=_tree("beta"),
            items=[Item(title="three", detail="d3", importance=Importance.important)],
            failure="crashed",
        ),
        Answer(
            tree=_tree("alpha", wording=2),
            items=[Item(title="four", detail="d4", importance=Importance.important)],
        ),
    ]

    findings = findings_of(answers)

    assert [(f.id, f.item.title, f.tree.name) for f in findings] == [
        ("f1", "one", "tree/alpha/w1/e1"),
        ("f2", "two", "tree/alpha/w1/e1"),
        ("f3", "four", "tree/alpha/w2/e1"),
    ]


def test_a_clean_grouping_has_no_problems() -> None:
    grouping = Grouping(
        groups=[
            Group(title="First and third", members=["f1", "f3"]),
            Group(title="Second", members=["f2"]),
        ]
    )

    assert grouping_problems(grouping, FINDINGS) == []


def test_every_problem_kind_is_named() -> None:
    grouping = Grouping(
        groups=[
            Group(title="A", members=["f1", "f1", "f99"]),
            Group(title="B", members=["f1"]),
            Group(title="Empty", members=[]),
        ]
    )

    problems = grouping_problems(grouping, FINDINGS)

    assert any("f2 is missing" in problem for problem in problems)
    assert any("f3 is missing" in problem for problem in problems)
    assert any("f99 is invented" in problem for problem in problems)
    assert any("f1 appears 3 times" in problem for problem in problems)
    assert any("group 'Empty' is empty" in problem for problem in problems)


def test_a_repair_of_each_kind_is_one_sentence_and_leaves_a_clean_grouping() -> None:
    grouping = Grouping(
        groups=[
            Group(title="A", members=["f1", "f1", "f99"]),
            Group(title="B", members=["f1"]),
            Group(title="Empty", members=[]),
        ]
    )

    fixed, repairs = repaired(grouping, FINDINGS)

    assert grouping_problems(fixed, FINDINGS) == []
    assert [(group.title, group.members) for group in fixed.groups] == [
        ("A", ["f1"]),
        ("Second", ["f2"]),
        ("Third", ["f3"]),
    ]
    assert any("invented finding f99" in repair for repair in repairs)
    assert any("repeated finding f1" in repair for repair in repairs)
    assert any("missing finding f2" in repair for repair in repairs)
    assert any("missing finding f3" in repair for repair in repairs)
    assert any("empty group 'Empty'" in repair for repair in repairs)
    assert all(repair.endswith(".") for repair in repairs)


def test_group_b_left_empty_by_the_repair_is_dropped() -> None:
    grouping = Grouping(groups=[Group(title="A", members=["f1"]), Group(title="B", members=["f1"])])

    fixed, repairs = repaired(grouping, [_finding("f1")])

    assert [(group.title, group.members) for group in fixed.groups] == [("A", ["f1"])]
    assert any("left empty" in repair for repair in repairs)


def test_missing_findings_get_their_own_group_titled_by_the_item() -> None:
    fixed, repairs = repaired(Grouping(groups=[]), FINDINGS)

    assert [(group.title, group.members) for group in fixed.groups] == [
        ("First", ["f1"]),
        ("Second", ["f2"]),
        ("Third", ["f3"]),
    ]
    assert len(repairs) == 3


def test_a_clean_grouping_repairs_to_itself_with_no_sentences() -> None:
    grouping = Grouping(
        groups=[Group(title="A", members=["f1", "f2"]), Group(title="B", members=["f3"])]
    )

    fixed, repairs = repaired(grouping, FINDINGS)

    assert fixed == grouping
    assert repairs == []
