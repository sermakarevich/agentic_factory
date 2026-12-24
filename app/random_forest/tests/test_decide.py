"""Rare items are decided by the checkers' votes over the checkers ASKED:
more than half keeping keeps, more than half dropping drops, anything else
(too few votes because a checker failed or stayed silent) disputes; common
items stay unchanged, votes for unknown ids are ignored, a checker's first
vote on an item counts, and a nonsense vote stays on the item marked why it
is not counted."""

import pytest

from random_forest.contract import (
    CheckerVote,
    Decision,
    Importance,
    MergedItem,
    Vote,
    Votes,
    WhyRare,
)
from random_forest.decide import decided, missing_votes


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


def _vote(
    item_id: str,
    keep: bool,
    reason: str = "checked it",
    why: WhyRare | None = None,
    importance: Importance | None = None,
    duplicate_of: str = "",
) -> Vote:
    """One checker's vote on one item: a keep is `valuable`, a drop is
    `wrong`, unless a `why` is given."""
    return Vote(
        item=item_id,
        keep=keep,
        why=why if why is not None else (WhyRare.valuable if keep else WhyRare.wrong),
        importance=importance,
        duplicate_of=duplicate_of,
        reason=reason,
    )


COMMON = _item("I01", rare=False)
RARE = _item("I02")


def test_common_items_are_unchanged_even_when_voted_on() -> None:
    decided_items = decided(
        [COMMON, RARE],
        {"alpha": Votes(votes=[_vote("I01", keep=False), _vote("I02", keep=True)])},
        asked=1,
    )

    assert decided_items[0] == COMMON.model_copy(update={"votes": [], "decision": Decision.common})
    assert decided_items[1].decision == Decision.kept


def test_more_keeps_keeps_and_more_drops_drops() -> None:
    votes = {
        "alpha": Votes(votes=[_vote("I02", keep=True), _vote("I03", keep=False)]),
        "beta": Votes(votes=[_vote("I02", keep=True), _vote("I03", keep=False)]),
        "gamma": Votes(votes=[_vote("I02", keep=False)]),
    }

    kept, dropped = decided([RARE, _item("I03")], votes, asked=3)

    assert kept.decision == Decision.kept
    assert dropped.decision == Decision.dropped


def test_a_tie_is_disputed_and_missing_votes_are_disputed_too() -> None:
    tied, voteless = decided(
        [RARE, _item("I04")],
        {
            "alpha": Votes(votes=[_vote("I02", keep=True)]),
            "beta": Votes(votes=[_vote("I02", keep=False)]),
        },
        asked=2,
    )

    assert tied.decision == Decision.disputed
    assert voteless.decision == Decision.disputed
    assert voteless.votes == []


@pytest.mark.parametrize("keep", [True, False])
def test_one_silent_checker_of_two_leaves_the_item_disputed(keep: bool) -> None:
    # only alpha voted; beta was asked but cast nothing, so the vote is one
    # of two asked, not more than half: one checker alone keeps or drops nothing
    [item] = decided([RARE], {"alpha": Votes(votes=[_vote("I02", keep=keep)])}, asked=2)

    assert item.decision == Decision.disputed
    assert len(item.votes) == 1


def test_votes_for_unknown_ids_are_ignored() -> None:
    [item] = decided(
        [RARE],
        {"alpha": Votes(votes=[_vote("I99", keep=True), _vote("f1", keep=True)])},
        asked=1,
    )

    assert item.votes == []
    assert item.decision == Decision.disputed


def test_a_checkers_first_vote_on_an_item_counts() -> None:
    [item] = decided(
        [RARE],
        {
            "alpha": Votes(
                votes=[
                    _vote("I02", keep=True, importance=Importance.critical, reason="first"),
                    _vote("I02", keep=False, reason="second"),
                ]
            ),
            "beta": Votes(votes=[_vote("I02", keep=False)]),
        },
        asked=2,
    )

    # first alpha vote (keep) + beta drop = tie, disputed; the second alpha
    # vote would have made it dropped
    assert item.decision == Decision.disputed
    assert item.votes == [
        CheckerVote(
            model="alpha",
            keep=True,
            why=WhyRare.valuable,
            importance=Importance.critical,
            reason="first",
        ),
        CheckerVote(model="beta", keep=False, why=WhyRare.wrong, reason="checked it"),
    ]


def test_the_original_items_are_not_changed() -> None:
    decided([RARE], {"alpha": Votes(votes=[_vote("I02", keep=True)])}, asked=1)

    assert RARE.votes == []
    assert RARE.decision == Decision.common


def test_missing_votes_names_the_rare_items_not_voted_on() -> None:
    items = [COMMON, RARE, _item("I03")]

    missing = missing_votes(items, Votes(votes=[_vote("I02", keep=True)]))

    assert missing == ["I03"]


def test_a_vote_that_is_not_counted_is_still_not_missing() -> None:
    # a keep without valuable is nonsense and not counted, but the
    # checker did vote on the item
    nonsense = _vote("I02", keep=True, why=WhyRare.wrong)

    assert missing_votes([COMMON, RARE], Votes(votes=[nonsense])) == []


def test_a_keep_without_valuable_is_kept_but_not_counted() -> None:
    [item] = decided(
        [RARE],
        {"alpha": Votes(votes=[_vote("I02", keep=True, why=WhyRare.wrong)])},
        asked=1,
    )

    assert item.decision == Decision.disputed
    assert item.votes == [
        CheckerVote(
            model="alpha",
            keep=True,
            why=WhyRare.wrong,
            reason="checked it",
            ignored="keep is only with valuable",
        )
    ]


def test_a_drop_with_valuable_is_kept_but_not_counted() -> None:
    [item] = decided(
        [RARE],
        {"alpha": Votes(votes=[_vote("I02", keep=False, why=WhyRare.valuable)])},
        asked=1,
    )

    assert item.decision == Decision.disputed
    assert item.votes[0].ignored == "drop cannot use valuable"


def test_a_counted_duplicate_names_the_common_item() -> None:
    _, item = decided(
        [COMMON, RARE],
        {
            "alpha": Votes(
                votes=[_vote("I02", keep=False, why=WhyRare.duplicate, duplicate_of="I01")]
            )
        },
        asked=1,
    )

    assert item.decision == Decision.dropped
    assert item.votes[0].duplicate_of == "I01"
    assert item.votes[0].ignored == ""


def test_a_duplicate_naming_nothing_valid_is_not_counted() -> None:
    _, item = decided(
        [COMMON, RARE],
        {
            "alpha": Votes(
                votes=[_vote("I02", keep=False, why=WhyRare.duplicate, duplicate_of="I99")]
            )
        },
        asked=1,
    )

    assert item.decision == Decision.disputed
    assert item.votes[0].ignored == "duplicate_of names no common or earlier rare item"


def test_two_copies_voted_duplicate_of_each_other_never_both_drop() -> None:
    items = [_item("I02"), _item("I03")]
    votes = {
        "alpha": Votes(
            votes=[
                _vote("I02", keep=False, why=WhyRare.duplicate, duplicate_of="I03"),
                _vote("I03", keep=False, why=WhyRare.duplicate, duplicate_of="I02"),
            ]
        ),
        "beta": Votes(
            votes=[
                _vote("I02", keep=False, why=WhyRare.duplicate, duplicate_of="I03"),
                _vote("I03", keep=False, why=WhyRare.duplicate, duplicate_of="I02"),
            ]
        ),
    }

    first, second = decided(items, votes, asked=2)

    # the first copy may not be a duplicate of the second: its votes are not
    # counted, so it is disputed, never dropped; the second copy may be a
    # duplicate of the first, and drops
    assert first.decision == Decision.disputed
    assert first.votes[0].ignored == "duplicate_of names no common or earlier rare item"
    assert second.decision == Decision.dropped
    assert second.votes[0].ignored == ""
