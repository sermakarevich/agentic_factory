"""The trees a request asks for (models x wordings x executions), the
wordings it is asked in (the author's first, rewrites cycled to fill), and
the run state with its counts and outcome."""

import pytest

from random_forest.contract import (
    Answer,
    Checker,
    Decision,
    Importance,
    Item,
    MergedItem,
    RandomForestRequest,
    Spend,
    Tree,
    model_of,
)
from random_forest.forest import Forest, rare_batches, trees_of, wordings_of


def _request(**overrides: object) -> RandomForestRequest:
    """A valid request: two models, `/work` in, `/out` out, with overrides."""
    fields: dict[str, object] = {
        "prompt": "Find the bugs",
        "models": ["claude:alpha", "claude:beta"],
        "variations": 2,
        "executions": 2,
        "workdir": "/work",
        "output_dir": "/out",
    }
    fields.update(overrides)
    return RandomForestRequest.model_validate(fields)


def _tree(label: str, wording: int = 1, execution: int = 1) -> Tree:
    """One tree on the model `claude:<label>`."""
    return Tree(model=model_of(f"claude:{label}"), wording=wording, execution=execution)


def _item(item_id: str, rare: bool = False, decision: Decision = Decision.common) -> MergedItem:
    """One merged item with the given rarity and decision."""
    return MergedItem(
        id=item_id,
        title=item_id,
        detail="d",
        members=["f1"],
        trees=1,
        share=0.5,
        by_model={"alpha": 1},
        by_wording={1: 1},
        rare=rare,
        decision=decision,
    )


def test_trees_of_is_models_x_wordings_x_executions() -> None:
    trees = trees_of(_request())

    assert [tree.name for tree in trees] == [
        "tree/alpha/w1/e1",
        "tree/alpha/w1/e2",
        "tree/alpha/w2/e1",
        "tree/alpha/w2/e2",
        "tree/beta/w1/e1",
        "tree/beta/w1/e2",
        "tree/beta/w2/e1",
        "tree/beta/w2/e2",
    ]


def test_one_variation_is_the_authors_prompt_alone() -> None:
    request = _request(variations=1)

    assert wordings_of(request, ["another wording", "and another"]) == ["Find the bugs"]


def test_wordings_put_the_prompt_first_then_the_rewrites() -> None:
    request = _request(variations=3)

    assert wordings_of(request, ["second", "third"]) == ["Find the bugs", "second", "third"]


def test_too_few_rewrites_are_cycled_to_fill_the_wordings() -> None:
    request = _request(variations=4)

    assert wordings_of(request, ["only one"]) == [
        "Find the bugs",
        "only one",
        "only one",
        "only one",
    ]
    assert wordings_of(request, ["a", "b"]) == ["Find the bugs", "a", "b", "a"]


def test_blank_and_duplicate_rewrites_are_dropped() -> None:
    request = _request(variations=3)

    rewrites = ["", "   ", "Find the bugs", "a", "a", " a ", "b"]
    assert wordings_of(request, rewrites) == ["Find the bugs", "a", "b"]


def test_no_surviving_rewrite_repeats_the_prompt_so_the_length_holds() -> None:
    request = _request(variations=3)

    assert wordings_of(request, ["", "Find the bugs"]) == ["Find the bugs"] * 3


def test_the_forest_counts_its_answers_items_and_spend() -> None:
    forest = Forest(
        request=_request(),
        answers=[
            Answer(
                tree=_tree("alpha"),
                items=[Item(title="t", detail="d", importance=Importance.important)],
                spend=Spend(jobs=1, cost_usd=1.0),
            ),
            Answer(tree=_tree("beta"), failure="crashed", spend=Spend(jobs=1, unknown=1)),
        ],
        items=[
            _item("I01"),
            _item("I02", rare=True, decision=Decision.kept),
            _item("I03", rare=True, decision=Decision.disputed),
            # a rare item before the vote still carries the default decision;
            # it is rare, so it is not a common item
            _item("I04", rare=True),
        ],
        checkers=[Checker(model="alpha", spend=Spend(jobs=1, cost_usd=0.5))],
        llm_spend=Spend(jobs=2, cost_usd=2.0),
    )

    assert [answer.tree.model.label for answer in forest.answered] == ["alpha"]
    assert [answer.tree.model.label for answer in forest.failed] == ["beta"]
    assert (forest.answered_trees, forest.failed_trees) == (1, 1)
    assert [item.id for item in forest.rare_items] == ["I02", "I03", "I04"]
    assert [item.id for item in forest.common_items] == ["I01"]
    assert forest.total_spend == Spend(cost_usd=3.5, jobs=5, unknown=1)


def test_the_outcome_carries_the_run() -> None:
    forest = Forest(
        request=_request(),
        answers=[
            Answer(tree=_tree("alpha"), items=[]),
            Answer(tree=_tree("beta"), failure="no answer"),
        ],
        items=[_item("I01"), _item("I02", rare=True, decision=Decision.dropped)],
        llm_spend=Spend(jobs=1),
    )

    outcome = forest.outcome()

    assert outcome.output_dir == "/out"
    assert (outcome.report_path, outcome.result_path) == ("/out/report.md", "/out/result.json")
    assert (outcome.trees, outcome.failed_trees) == (2, 1)
    assert outcome.decisions == {
        Decision.common: 1,
        Decision.kept: 0,
        Decision.disputed: 0,
        Decision.dropped: 1,
    }
    assert outcome.spend == Spend(jobs=1)


def test_rare_batches_splits_in_order_and_refuses_non_positive_limit() -> None:
    items = [_item(f"I0{n}", rare=True) for n in range(1, 6)]

    assert [[item.id for item in batch] for batch in rare_batches(items, 2)] == [
        ["I01", "I02"],
        ["I03", "I04"],
        ["I05"],
    ]
    assert rare_batches([], 2) == []
    with pytest.raises(ValueError, match="max_items"):
        rare_batches(items, 0)
