"""Naming the findings and checking the merger's grouping: every finding id
in exactly one group, asked again with the problems when it is not, and
repaired in code after the last attempt."""

from collections import Counter

from decision_tree.contract import Answer, Finding, Group, Grouping


def findings_of(answers: list[Answer]) -> list[Finding]:
    """Every item an answered tree returned, named `f1`, `f2`, ... in order.
    Failed trees contribute no findings."""
    findings: list[Finding] = []
    for answer in answers:
        if not answer.ok:
            continue
        for item in answer.items:
            findings.append(Finding(id=f"f{len(findings) + 1}", tree=answer.tree, item=item))
    return findings


def grouping_problems(grouping: Grouping, findings: list[Finding]) -> list[str]:
    """Every reason the grouping cannot be counted: finding ids missing from
    every group, invented ids no finding has, ids in more than one group (or
    twice in one), and empty groups. Empty when the grouping is clean."""
    known = {finding.id for finding in findings}
    counts = Counter(member for group in grouping.groups for member in group.members)
    return [
        *_missing_problems(findings, counts),
        *_invented_problems(grouping, known),
        *_repeated_problems(findings, counts),
        *_empty_problems(grouping),
    ]


def repaired(grouping: Grouping, findings: list[Finding]) -> tuple[Grouping, list[str]]:
    """The grouping made countable, and one plain sentence per repair:
    invented ids dropped, a repeated id kept in its first group, each missing
    id given its own group titled by its item, and empty groups dropped."""
    by_id = {finding.id: finding for finding in findings}
    seen: set[str] = set()
    groups: list[Group] = []
    repairs: list[str] = []
    for index, group in enumerate(grouping.groups, start=1):
        members, group_repairs = _kept_members(group, index, by_id, seen)
        repairs.extend(group_repairs)
        if members:
            groups.append(Group(title=group.title, members=members))
        elif group.members:
            repairs.append(f"Dropped group {_group_name(group, index)}, left empty after repairs.")
    repairs.extend(_missing_groups(findings, seen, groups))
    return Grouping(groups=groups), repairs


def _missing_problems(findings: list[Finding], counts: Counter[str]) -> list[str]:
    """One problem per finding id that is in no group."""
    return [
        f"{finding.id} is missing from every group"
        for finding in findings
        if counts[finding.id] == 0
    ]


def _invented_problems(grouping: Grouping, known: set[str]) -> list[str]:
    """One problem per id the merger invented (no finding has it), in the
    order the merger first named it."""
    problems: list[str] = []
    seen: set[str] = set()
    for group in grouping.groups:
        for member in group.members:
            if member not in known and member not in seen:
                seen.add(member)
                problems.append(f"{member} is invented: no finding has that id")
    return problems


def _repeated_problems(findings: list[Finding], counts: Counter[str]) -> list[str]:
    """One problem per finding id named more than once: in more than one
    group, or twice in one group."""
    return [
        f"{finding.id} appears {counts[finding.id]} times; it must be in exactly one group"
        for finding in findings
        if counts[finding.id] > 1
    ]


def _empty_problems(grouping: Grouping) -> list[str]:
    """One problem per group with no members."""
    return [
        f"group {_group_name(group, index)} is empty"
        for index, group in enumerate(grouping.groups, start=1)
        if not group.members
    ]


def _group_name(group: Group, index: int) -> str:
    """How a group is named in a problem or a repair: its title when it has
    one, else its place (`group 2`)."""
    return repr(group.title) if group.title else f"{index}"


def _kept_members(
    group: Group, index: int, by_id: dict[str, Finding], seen: set[str]
) -> tuple[list[str], list[str]]:
    """The members of `group` that survive repair and the sentences for those
    that do not: invented ids dropped, a repeated id kept only in its first
    group. `seen` grows with every kept id, across groups."""
    if not group.members:
        return [], [f"Dropped empty group {_group_name(group, index)}."]
    members: list[str] = []
    repairs: list[str] = []
    for member in group.members:
        if member not in by_id:
            repairs.append(
                f"Dropped invented finding {member} from group {_group_name(group, index)}."
            )
        elif member in seen:
            repairs.append(
                f"Removed repeated finding {member} from group {_group_name(group, index)}; "
                "it stays in its first group."
            )
        else:
            seen.add(member)
            members.append(member)
    return members, repairs


def _missing_groups(findings: list[Finding], seen: set[str], groups: list[Group]) -> list[str]:
    """Each finding no group kept gets its own group, titled by its item;
    the groups are appended to and one sentence per missing finding returned."""
    repairs: list[str] = []
    for finding in findings:
        if finding.id in seen:
            continue
        groups.append(Group(title=finding.item.title, members=[finding.id]))
        repairs.append(f"Gave missing finding {finding.id} its own group {finding.item.title!r}.")
    return repairs
