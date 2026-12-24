"""Deciding the rare items from the checkers' votes: an item is kept when
more than half of the checkers asked voted keep, and dropped when more than
half voted drop; anything else (a tie, or too few votes because a checker
failed or stayed silent) leaves it disputed, for the human. Common items
are never voted on and stay as they are. A vote that makes no sense — a
keep without `valuable`, a drop with it, or a duplicate that names no
common or earlier rare item — is kept on the item but not counted."""

from random_forest.contract import (
    CheckerVote,
    Decision,
    MergedItem,
    Vote,
    Votes,
    WhyRare,
)


def decided(items: list[MergedItem], votes: dict[str, Votes], asked: int) -> list[MergedItem]:
    """The items with their rare decisions made: common items unchanged,
    votes for unknown ids ignored, and a checker's first vote on an item is
    the one that counts when it votes twice. `asked` is how many checkers
    were asked, so a checker that failed or stayed silent leaves its share
    of the sum uncast."""
    by_item = _votes_by_item(items, votes)
    decided_items: list[MergedItem] = []
    for item in items:
        if not item.rare:
            decided_items.append(item)
            continue
        item_votes = by_item.get(item.id, [])
        decided_items.append(
            item.model_copy(update={"votes": item_votes, "decision": _decision(item_votes, asked)})
        )
    return decided_items


def missing_votes(items: list[MergedItem], votes: Votes) -> list[str]:
    """The ids of the rare items this checker did not vote on, in item
    order. A vote that was not counted is still a vote on the item, so it
    is not missing."""
    voted = {vote.item for vote in votes.votes}
    return [item.id for item in items if item.rare and item.id not in voted]


def _votes_by_item(
    items: list[MergedItem], votes: dict[str, Votes]
) -> dict[str, list[CheckerVote]]:
    """Every first vote by item id, in checker order: only votes on rare
    items, each marked with why it is not counted when it makes no sense."""
    rare_ids = {item.id for item in items if item.rare}
    common_ids = {item.id for item in items if not item.rare}
    position = {item.id: index for index, item in enumerate(items)}
    by_item: dict[str, list[CheckerVote]] = {}
    for label, checker_votes in votes.items():
        seen: set[str] = set()
        for vote in checker_votes.votes:
            if vote.item not in rare_ids or vote.item in seen:
                continue
            seen.add(vote.item)
            by_item.setdefault(vote.item, []).append(
                _checker_vote(label, vote, common_ids, rare_ids, position)
            )
    return by_item


def _checker_vote(
    label: str,
    vote: Vote,
    common_ids: set[str],
    rare_ids: set[str],
    position: dict[str, int],
) -> CheckerVote:
    """A checker's stated vote with the checker's label attached, and the
    reason it is not counted when it makes no sense."""
    return CheckerVote(
        model=label,
        keep=vote.keep,
        why=vote.why,
        importance=vote.importance,
        duplicate_of=vote.duplicate_of,
        reason=vote.reason,
        ignored=_ignored_reason(vote, common_ids, rare_ids, position),
    )


def _ignored_reason(
    vote: Vote, common_ids: set[str], rare_ids: set[str], position: dict[str, int]
) -> str:
    """Why this vote is not counted, in one short phrase; empty when it
    counts. A keep is only with `valuable`, a drop never with it, and a
    drop as a duplicate only when `duplicate_of` names a common item or a
    rare item listed earlier than the one voted on."""
    if vote.keep and vote.why is not WhyRare.valuable:
        return "keep is only with valuable"
    if not vote.keep and vote.why is WhyRare.valuable:
        return "drop cannot use valuable"
    if (
        not vote.keep
        and vote.why is WhyRare.duplicate
        and not _duplicate_is_valid(vote, common_ids, rare_ids, position)
    ):
        return "duplicate_of names no common or earlier rare item"
    return ""


def _duplicate_is_valid(
    vote: Vote, common_ids: set[str], rare_ids: set[str], position: dict[str, int]
) -> bool:
    """Whether `duplicate_of` names something the item may duplicate: a
    common item, or a rare item earlier in the list than the item voted on
    (of two copies, the first is judged on its own merit, never as a
    duplicate of the second)."""
    if vote.duplicate_of in common_ids:
        return True
    return vote.duplicate_of in rare_ids and position[vote.duplicate_of] < position[vote.item]


def _decision(votes: list[CheckerVote], asked: int) -> Decision:
    """More than half of the checkers asked keeping keeps, more than half
    dropping drops; anything else disputes. Votes that were not counted
    count for neither side."""
    counted = [vote for vote in votes if not vote.ignored]
    keeps = sum(1 for vote in counted if vote.keep)
    drops = len(counted) - keeps
    if keeps * 2 > asked:
        return Decision.kept
    if drops * 2 > asked:
        return Decision.dropped
    return Decision.disputed
