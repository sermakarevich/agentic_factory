"""Counting a grouping: one merged item per group, in how many distinct
trees it came back (overall, per model, per wording), and whether it is rare."""

from collections.abc import Mapping

from random_forest.contract import Answer, Finding, Group, Grouping, Importance, MergedItem

_IMPORTANCE_RANK: dict[Importance, int] = {
    Importance.minor: 1,
    Importance.important: 2,
    Importance.critical: 3,
}


def merged(
    grouping: Grouping, findings: list[Finding], answers: list[Answer], rare_share: float
) -> list[MergedItem]:
    """One merged item per non-empty group: most trees first, ties in the
    order first found, ids `I01`, `I02`, ... in that order. `trees` counts
    distinct trees (one tree listing it twice counts once) and `share` is
    over the answered trees only. Detail and where come from the member with
    the longest detail, never from the merger; a blank group title takes
    that member's title instead."""
    by_id: dict[str, Finding] = {}
    for finding in findings:
        by_id.setdefault(finding.id, finding)
    first_found = {finding.id: index for index, finding in enumerate(findings)}
    ok_answers = [answer for answer in answers if answer.ok]
    rows: list[tuple[int, MergedItem]] = []
    for group in grouping.groups:
        members = _members_of(group, by_id)
        if members:
            rows.append(_merged_item(group, members, ok_answers, rare_share, first_found))
    ordered = sorted(rows, key=lambda row: (-row[1].trees, row[0]))
    return [
        item.model_copy(update={"id": f"I{number:02d}"})
        for number, (_, item) in enumerate(ordered, start=1)
    ]


def is_rare(
    trees: int,
    answered: int,
    by_model: dict[str, int],
    by_wording: dict[int, int],
    rare_share: float,
) -> bool:
    """Whether an item is rare: at most `rare_share` of the answered trees
    returned it, or only one model did while two or more models answered,
    or only one wording did while two or more wordings answered (an item
    can be returned by half the trees yet still be one model's, or one
    wording's, alone). With at most one answered tree nothing is rare."""
    if answered <= 1:
        return False
    if trees / answered <= rare_share:
        return True
    if _only_one_returned(by_model):
        return True
    return _only_one_returned(by_wording)


def _only_one_returned[Key](counts: Mapping[Key, int]) -> bool:
    """Whether exactly one of two or more keys returned the item."""
    returning = sum(1 for count in counts.values() if count > 0)
    return returning == 1 and len(counts) > returning


def _members_of(group: Group, by_id: dict[str, Finding]) -> list[Finding]:
    """The group's findings that exist, each once, in the group's order."""
    members: list[Finding] = []
    seen: set[str] = set()
    for member in group.members:
        if member in by_id and member not in seen:
            seen.add(member)
            members.append(by_id[member])
    return members


def _merged_item(
    group: Group,
    members: list[Finding],
    ok_answers: list[Answer],
    rare_share: float,
    first_found: dict[str, int],
) -> tuple[int, MergedItem]:
    """One group counted into a merged item (its id is set once the order is
    known) with its first-found place for the tie-break. A blank group
    title takes the title of the member with the longest detail."""
    by_model = _by_model(members, ok_answers)
    by_wording = _by_wording(members, ok_answers)
    by_importance = _by_importance(members)
    trees = len({finding.tree.name for finding in members})
    longest = max(members, key=lambda finding: len(finding.item.detail))
    item = MergedItem(
        id="",
        title=group.title if group.title.strip() else longest.item.title,
        detail=longest.item.detail,
        where=longest.item.where,
        members=[finding.id for finding in members],
        trees=trees,
        share=trees / len(ok_answers) if ok_answers else 0.0,
        by_model=by_model,
        by_wording=by_wording,
        by_importance=by_importance,
        rare=is_rare(trees, len(ok_answers), by_model, by_wording, rare_share),
    )
    return min(first_found[finding.id] for finding in members), item


def _model_labels(ok_answers: list[Answer]) -> list[str]:
    """Every model label with at least one answered tree, in the order the
    answered trees first name it."""
    labels: list[str] = []
    for answer in ok_answers:
        if answer.tree.model.label not in labels:
            labels.append(answer.tree.model.label)
    return labels


def _wording_numbers(ok_answers: list[Answer]) -> list[int]:
    """Every wording number with at least one answered tree, in the order
    the answered trees first name it."""
    numbers: list[int] = []
    for answer in ok_answers:
        if answer.tree.wording not in numbers:
            numbers.append(answer.tree.wording)
    return numbers


def _by_model(members: list[Finding], ok_answers: list[Answer]) -> dict[str, int]:
    """Distinct trees per model label over the members; every model with an
    answered tree present, zeros included."""
    return {
        label: len({f.tree.name for f in members if f.tree.model.label == label})
        for label in _model_labels(ok_answers)
    }


def _by_wording(members: list[Finding], ok_answers: list[Answer]) -> dict[int, int]:
    """Distinct trees per wording number over the members; every wording
    with an answered tree present, zeros included."""
    return {
        number: len({f.tree.name for f in members if f.tree.wording == number})
        for number in _wording_numbers(ok_answers)
    }


def _by_importance(members: list[Finding]) -> dict[Importance, int]:
    """Distinct trees per importance level over the members, zeros included;
    when one tree listed the item more than once, its highest importance
    counts."""
    highest_by_tree: dict[str, Importance] = {}
    for finding in members:
        name = finding.tree.name
        level = finding.item.importance
        previous = highest_by_tree.get(name)
        if previous is None or _IMPORTANCE_RANK[level] > _IMPORTANCE_RANK[previous]:
            highest_by_tree[name] = level
    counts = dict.fromkeys(Importance, 0)
    for level in highest_by_tree.values():
        counts[level] += 1
    return counts
