"""Rare items are decided by the checkers' votes: more keeps keeps, more
drops drops, a tie or no votes disputes; common items stay unchanged, votes
for unknown ids are ignored, and a checker's first vote on an item counts."""

from decision_tree.contract import (
    CheckerVote,
    Decision,
    MergedItem,
    Vote,
    Votes,
    WhyRare,
)
from decision_tree.decide import decided


def _item(item_id: str, rare: bool = True) -> MergedItem:
    """One merged item, rare unless told otherwise."""
    return MergedItem(
        id=item_id,
        title=item_id,
        detail="d",
        members=["f1"],
        trees=1,
        share=0.25,
        by_model={"alpha": 1, "beta": 0},
        by_wording={1: 1},
        rare=rare,
    )


def _vote(item_id: str, keep: bool, reason: str = "checked it") -> Vote:
    """One checker's vote on one item."""
    return Vote(item=item_id, keep=keep, why=WhyRare.easy_to_miss, reason=reason)


COMMON = _item("I01", rare=False)
RARE = _item("I02")


def test_common_items_are_unchanged_even_when_voted_on() -> None:
    decided_items = decided(
        [COMMON, RARE],
        {"alpha": Votes(votes=[_vote("I01", keep=False), _vote("I02", keep=True)])},
    )

    assert decided_items[0] == COMMON.model_copy(update={"votes": [], "decision": Decision.common})
    assert decided_items[1].decision == Decision.kept


def test_more_keeps_keeps_and_more_drops_drops() -> None:
    votes = {
        "alpha": Votes(votes=[_vote("I02", keep=True), _vote("I03", keep=False)]),
        "beta": Votes(votes=[_vote("I02", keep=True), _vote("I03", keep=False)]),
        "gamma": Votes(votes=[_vote("I02", keep=False)]),
    }

    kept, dropped = decided([RARE, _item("I03")], votes)

    assert kept.decision == Decision.kept
    assert dropped.decision == Decision.dropped


def test_a_tie_is_disputed_and_missing_votes_are_disputed_too() -> None:
    tied, voteless = decided(
        [RARE, _item("I04")],
        {
            "alpha": Votes(votes=[_vote("I02", keep=True)]),
            "beta": Votes(votes=[_vote("I02", keep=False)]),
        },
    )

    assert tied.decision == Decision.disputed
    assert voteless.decision == Decision.disputed
    assert voteless.votes == []


def test_votes_for_unknown_ids_are_ignored() -> None:
    [item] = decided(
        [RARE],
        {"alpha": Votes(votes=[_vote("I99", keep=True), _vote("f1", keep=True)])},
    )

    assert item.votes == []
    assert item.decision == Decision.disputed


def test_a_checkers_first_vote_on_an_item_counts() -> None:
    [item] = decided(
        [RARE],
        {
            "alpha": Votes(
                votes=[
                    _vote("I02", keep=True, reason="first"),
                    _vote("I02", keep=False, reason="second"),
                ]
            ),
            "beta": Votes(votes=[_vote("I02", keep=False)]),
        },
    )

    # first alpha vote (keep) + beta drop = tie, disputed; the second alpha
    # vote would have made it dropped
    assert item.decision == Decision.disputed
    assert item.votes == [
        CheckerVote(model="alpha", keep=True, why=WhyRare.easy_to_miss, reason="first"),
        CheckerVote(model="beta", keep=False, why=WhyRare.easy_to_miss, reason="checked it"),
    ]


def test_the_original_items_are_not_changed() -> None:
    decided([RARE], {"alpha": Votes(votes=[_vote("I02", keep=True)])})

    assert RARE.votes == []
    assert RARE.decision == Decision.common
