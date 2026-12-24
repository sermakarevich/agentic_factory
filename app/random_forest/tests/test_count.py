"""Merged items are counted in distinct trees (overall, per model, per
wording), most trees first with ties first-found, share over the answered
trees only, detail from the longest member (its title too when the group's
is blank); an item is rare at or below rare_share of the answered trees, or
when only one of two or more models — or wordings — returned it."""

from random_forest.contract import (
    Answer,
    Group,
    Grouping,
    Importance,
    Item,
    Tree,
    model_of,
)
from random_forest.count import is_rare, merged
from random_forest.merge import findings_of


def _tree(label: str, wording: int = 1, execution: int = 1) -> Tree:
    """One tree on the model `claude:<label>`."""
    return Tree(model=model_of(f"claude:{label}"), wording=wording, execution=execution)


def _answer(
    label: str,
    wording: int = 1,
    execution: int = 1,
    titles: list[str] | None = None,
    failure: str = "",
    importance: Importance = Importance.important,
) -> Answer:
    """One tree's answer: an item per title, or a failure."""
    items = [
        Item(
            title=title,
            detail=f"detail of {title} in {label}",
            where=f"{title}.py:1",
            importance=importance,
        )
        for title in (titles or [])
    ]
    return Answer(tree=_tree(label, wording, execution), items=items, failure=failure)


def test_a_tree_listing_an_item_twice_counts_once() -> None:
    answers = [
        _answer("alpha", titles=["bug", "bug again"]),
        _answer("beta", titles=["bug from beta"]),
    ]
    findings = findings_of(answers)
    grouping = Grouping(groups=[Group(title="The bug", members=["f1", "f2", "f3"])])

    [item] = merged(grouping, findings, answers, rare_share=0.34)

    assert item.id == "I01"
    assert item.trees == 2
    assert item.share == 1.0
    assert item.by_model == {"alpha": 1, "beta": 1}
    assert item.members == ["f1", "f2", "f3"]


def test_detail_and_where_come_from_the_member_with_the_longest_detail() -> None:
    answers = [
        Answer(
            tree=_tree("alpha"),
            items=[
                Item(title="short", detail="short", where="a.py:1", importance=Importance.minor)
            ],
        ),
        Answer(
            tree=_tree("beta"),
            items=[
                Item(
                    title="long",
                    detail="a much longer detail with the evidence",
                    where="b.py:9",
                    importance=Importance.critical,
                )
            ],
        ),
    ]
    findings = findings_of(answers)
    grouping = Grouping(groups=[Group(title="Merger title", members=["f1", "f2"])])

    [item] = merged(grouping, findings, answers, rare_share=0.34)

    assert item.title == "Merger title"
    assert item.detail == "a much longer detail with the evidence"
    assert item.where == "b.py:9"
    assert item.by_importance == {
        Importance.critical: 1,
        Importance.important: 0,
        Importance.minor: 1,
    }


def test_a_tree_listing_an_item_twice_counts_once_at_its_highest_importance() -> None:
    answers = [
        Answer(
            tree=_tree("alpha"),
            items=[
                Item(title="first", detail="d1", importance=Importance.minor),
                Item(title="again", detail="d2", importance=Importance.critical),
            ],
        ),
        Answer(
            tree=_tree("beta"),
            items=[Item(title="from beta", detail="d3", importance=Importance.important)],
        ),
    ]
    findings = findings_of(answers)
    grouping = Grouping(groups=[Group(title="Point", members=["f1", "f2", "f3"])])

    [item] = merged(grouping, findings, answers, rare_share=0.34)

    assert item.trees == 2
    assert item.by_importance == {
        Importance.critical: 1,
        Importance.important: 1,
        Importance.minor: 0,
    }


def test_a_blank_group_title_takes_the_longest_detail_members_title() -> None:
    answers = [
        Answer(
            tree=_tree("alpha"),
            items=[
                Item(
                    title="short title",
                    detail="short",
                    where="a.py:1",
                    importance=Importance.important,
                )
            ],
        ),
        Answer(
            tree=_tree("beta"),
            items=[
                Item(
                    title="the long detail's title",
                    detail="a much longer detail with the evidence",
                    where="b.py:9",
                    importance=Importance.important,
                )
            ],
        ),
    ]
    findings = findings_of(answers)
    grouping = Grouping(groups=[Group(title="  ", members=["f1", "f2"])])

    [item] = merged(grouping, findings, answers, rare_share=0.34)

    assert item.title == "the long detail's title"


def test_failed_trees_are_left_out_of_the_share_and_the_model_columns() -> None:
    answers = [
        _answer("alpha", titles=["rare bug"]),
        _answer("beta", titles=["something else"]),
        _answer("beta", wording=2, titles=[], failure="crashed"),
        _answer("gamma", titles=[], failure="also crashed"),
    ]
    findings = findings_of(answers)
    grouping = Grouping(
        groups=[
            Group(title="Rare bug", members=["f1"]),
            Group(title="Something else", members=["f2"]),
        ]
    )

    items = merged(grouping, findings, answers, rare_share=0.34)

    # two trees answered (alpha, beta), so 1 of 2; gamma never answered and
    # is not a by_model column at all
    assert items[0].share == 0.5
    assert items[0].by_model == {"alpha": 1, "beta": 0}
    assert items[0].by_wording == {1: 1}


def test_by_model_and_by_wording_include_the_zeros() -> None:
    answers = [
        _answer("alpha", wording=1, titles=["bug"]),
        _answer("alpha", wording=2, titles=["other"]),
        _answer("beta", wording=1, titles=["other"]),
    ]
    findings = findings_of(answers)
    grouping = Grouping(
        groups=[Group(title="Bug", members=["f1"]), Group(title="Other", members=["f2", "f3"])]
    )

    other, bug = merged(grouping, findings, answers, rare_share=0.34)

    assert (bug.trees, other.trees) == (1, 2)
    assert bug.by_model == {"alpha": 1, "beta": 0}
    assert bug.by_wording == {1: 1, 2: 0}
    assert other.by_model == {"alpha": 1, "beta": 1}
    assert other.by_wording == {1: 1, 2: 1}


def test_most_trees_first_and_ties_in_the_order_first_found() -> None:
    answers = [
        _answer("alpha", titles=["found first", "found second", "found third"]),
        _answer("beta", titles=["found second again"]),
    ]
    findings = findings_of(answers)
    # groups deliberately not in findings order; ties (1 tree each) follow
    # the order their members were first found, not the group order
    grouping = Grouping(
        groups=[
            Group(title="Third", members=["f3"]),
            Group(title="Second", members=["f2", "f4"]),
            Group(title="First", members=["f1"]),
        ]
    )

    items = merged(grouping, findings, answers, rare_share=0.34)

    assert [(item.id, item.title, item.trees) for item in items] == [
        ("I01", "Second", 2),
        ("I02", "First", 1),
        ("I03", "Third", 1),
    ]


def test_share_is_at_most_rare_share_makes_an_item_rare() -> None:
    # 1 of 3 answered trees is below 0.34
    assert is_rare(
        trees=1, answered=3, by_model={"a": 1, "b": 0}, by_wording={1: 1, 2: 0}, rare_share=0.34
    )
    # exactly at the share is rare ("at most")
    assert is_rare(
        trees=1, answered=2, by_model={"a": 1, "b": 0}, by_wording={1: 1, 2: 0}, rare_share=0.5
    )
    # above the share, from both models and both wordings, is not
    assert not is_rare(
        trees=2, answered=3, by_model={"a": 1, "b": 1}, by_wording={1: 1, 2: 1}, rare_share=0.34
    )


def test_only_one_model_returning_an_item_is_rare_at_6_of_12() -> None:
    # half the trees returned it, but all of them one model's: rare
    assert is_rare(
        trees=6, answered=12, by_model={"a": 6, "b": 0}, by_wording={1: 3, 2: 3}, rare_share=0.34
    )
    # the same 6 of 12 shared by both models is not rare
    assert not is_rare(
        trees=6, answered=12, by_model={"a": 3, "b": 3}, by_wording={1: 3, 2: 3}, rare_share=0.34
    )


def test_only_one_wording_returning_an_item_is_rare_at_6_of_12() -> None:
    # half the trees returned it, but all of them one wording's: rare
    assert is_rare(
        trees=6, answered=12, by_model={"a": 3, "b": 3}, by_wording={1: 6, 2: 0}, rare_share=0.34
    )
    # the same 6 of 12 shared by both wordings is not rare
    assert not is_rare(
        trees=6, answered=12, by_model={"a": 3, "b": 3}, by_wording={1: 3, 2: 3}, rare_share=0.34
    )


def test_with_only_one_model_answered_the_model_rule_does_not_apply() -> None:
    # one model answered all 12 trees; 6 of 12 is above the share, not rare
    assert not is_rare(
        trees=6, answered=12, by_model={"a": 6}, by_wording={1: 3, 2: 3}, rare_share=0.34
    )
    # ...but the share rule still applies to that one model
    assert is_rare(
        trees=1, answered=12, by_model={"a": 1}, by_wording={1: 1, 2: 0}, rare_share=0.34
    )


def test_with_only_one_wording_answered_the_wording_rule_does_not_apply() -> None:
    # one wording answered all 12 trees; 6 of 12 is above the share, not rare
    assert not is_rare(
        trees=6, answered=12, by_model={"a": 3, "b": 3}, by_wording={1: 6}, rare_share=0.34
    )
    # ...but the share rule still applies to that one wording
    assert is_rare(
        trees=1, answered=12, by_model={"a": 1, "b": 0}, by_wording={1: 1}, rare_share=0.34
    )


def test_with_one_answered_tree_nothing_is_rare() -> None:
    assert not is_rare(trees=1, answered=1, by_model={"a": 1}, by_wording={1: 1}, rare_share=0.34)
    assert not is_rare(
        trees=0, answered=1, by_model={"a": 0, "b": 0}, by_wording={1: 0, 2: 0}, rare_share=0.34
    )
    assert not is_rare(trees=0, answered=0, by_model={}, by_wording={}, rare_share=0.34)


def test_merged_items_carry_the_rare_flag() -> None:
    answers = [
        _answer("alpha", titles=["everywhere", "alpha only"]),
        _answer("beta", titles=["everywhere"]),
    ]
    findings = findings_of(answers)
    grouping = Grouping(
        groups=[
            Group(title="Everywhere", members=["f1", "f3"]),
            Group(title="Alpha only", members=["f2"]),
        ]
    )

    everywhere, alpha_only = merged(grouping, findings, answers, rare_share=0.34)

    assert not everywhere.rare
    # 1 of 2 is above 0.34, but only one of two models returned it
    assert alpha_only.rare
