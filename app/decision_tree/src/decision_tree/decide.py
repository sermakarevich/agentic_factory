"""Deciding the rare items from the checkers' votes: more keeps keeps an
item, more drops drops it, and a tie (or no votes) leaves it disputed, for
the human. Common items are never voted on and stay as they are."""

from decision_tree.contract import (
    CheckerVote,
    Decision,
    MergedItem,
    Vote,
    Votes,
)


def decided(items: list[MergedItem], votes: dict[str, Votes]) -> list[MergedItem]:
    """The items with their rare decisions made: common items unchanged,
    votes for unknown ids ignored, and a checker's first vote on an item is
    the one that counts when it votes twice."""
    by_item = _votes_by_item({item.id for item in items if item.rare}, votes)
    decided_items: list[MergedItem] = []
    for item in items:
        if not item.rare:
            decided_items.append(item)
            continue
        item_votes = by_item.get(item.id, [])
        decided_items.append(
            item.model_copy(update={"votes": item_votes, "decision": _decision(item_votes)})
        )
    return decided_items


def _votes_by_item(rare_ids: set[str], votes: dict[str, Votes]) -> dict[str, list[CheckerVote]]:
    """Every counted vote by item id, in checker order: only votes on rare
    items, and only a checker's first vote on each item."""
    by_item: dict[str, list[CheckerVote]] = {}
    for label, checker_votes in votes.items():
        seen: set[str] = set()
        for vote in checker_votes.votes:
            if vote.item not in rare_ids or vote.item in seen:
                continue
            seen.add(vote.item)
            by_item.setdefault(vote.item, []).append(_checker_vote(label, vote))
    return by_item


def _checker_vote(label: str, vote: Vote) -> CheckerVote:
    """A checker's stated vote with the checker's label attached."""
    return CheckerVote(model=label, keep=vote.keep, why=vote.why, reason=vote.reason)


def _decision(votes: list[CheckerVote]) -> Decision:
    """More keeps keeps, more drops drops; equal votes, or none, dispute."""
    keeps = sum(1 for vote in votes if vote.keep)
    drops = len(votes) - keeps
    if keeps > drops:
        return Decision.kept
    if drops > keeps:
        return Decision.dropped
    return Decision.disputed
