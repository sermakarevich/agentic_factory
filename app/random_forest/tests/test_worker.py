"""A worker's record as files: the file name dashes the slashes, `save_worker`
writes the full json and the markdown and returns the json path, and the
markdown carries the header lines, the output in its shape, the worker's own
report when it has one, and the exact prompt last in a safe fence."""

import json
from pathlib import Path

from random_forest.contract import Spend, WorkerRecord
from random_forest.worker import save_worker, worker_filename, worker_md


def _record(**overrides: object) -> WorkerRecord:
    """A tree worker on `claude:alpha`, with `overrides` applied."""
    fields: dict[str, object] = {
        "name": "tree/alpha/w1/e1",
        "provider": "claude",
        "model": "alpha",
        "prompt": "Find the bugs in auth.py",
        "output": {
            "items": [
                {
                    "title": "Bad pipe",
                    "detail": "the pipe is not checked",
                    "where": "auth.py:10",
                    "importance": "critical",
                },
                {"title": "No detail here", "detail": "", "where": "", "importance": "minor"},
            ]
        },
        "report": {
            "task": "Find the bugs in auth.py",
            "done": ["listed 2 bugs"],
            "not_done": ["did not run the tests"],
            "problems": ["auth.py was truncated"],
            "verdict": "done",
        },
        "session_id": "ses_tree1",
        "duration_sec": 12.5,
        "spend": Spend(
            cost_usd=0.25,
            input_tokens=100,
            output_tokens=50,
            cache_read_tokens=20,
            cache_write_tokens=5,
            jobs=1,
        ),
    }
    fields.update(overrides)
    return WorkerRecord.model_validate(fields)


def test_the_file_name_dashes_every_slash() -> None:
    assert worker_filename(_record()) == "tree-alpha-w1-e1"
    assert worker_filename(_record(name="merge/2")) == "merge-2"
    assert worker_filename(_record(name="rephrase")) == "rephrase"
    assert worker_filename(_record(name="check/alpha")) == "check-alpha"


def test_save_worker_writes_both_files_and_returns_the_json_path(tmp_path: Path) -> None:
    record = _record()

    path = save_worker(str(tmp_path / "out"), record)

    assert path == str(tmp_path / "out" / "workers" / "tree-alpha-w1-e1.json")
    assert (tmp_path / "out" / "workers" / "tree-alpha-w1-e1.md").is_file()
    saved = json.loads(Path(path).read_text(encoding="utf-8"))
    assert saved == record.model_dump(mode="json")
    # the prompt and the output are held unchanged, nothing cut
    assert saved["prompt"] == "Find the bugs in auth.py"
    assert saved["output"]["items"][0]["detail"] == "the pipe is not checked"


def test_the_markdown_for_a_tree() -> None:
    text = worker_md(_record())

    assert text.startswith("# tree/alpha/w1/e1\n")
    assert "- model: claude:alpha" in text
    assert "- status: ok" in text
    assert "- session id: ses_tree1" in text
    assert "- duration: 12.5 sec" in text
    assert (
        "- spend: cost_usd=0.25, input_tokens=100, output_tokens=50, "
        "cache_read_tokens=20, cache_write_tokens=5, jobs=1, unknown=0" in text
    )
    assert "## Output" in text
    assert "### Bad pipe" in text
    assert "the pipe is not checked" in text
    assert "- importance: critical" in text
    assert "- where: auth.py:10" in text
    assert "### No detail here" in text
    assert "## Worker's own report" in text
    assert "- verdict: done" in text
    assert "- listed 2 bugs" in text
    assert "- did not run the tests" in text
    assert "- auth.py was truncated" in text
    # the prompt is last, in a fenced block holding it exactly
    assert text.index("## Prompt") > text.index("## Worker's own report")
    assert "## Prompt\n\n```\nFind the bugs in auth.py\n```" in text


def test_the_markdown_for_a_checker_lists_its_votes() -> None:
    record = _record(
        name="check/alpha",
        output={
            "votes": [
                {
                    "item": "I02",
                    "keep": True,
                    "why": "valuable",
                    "importance": "critical",
                    "reason": "checked auth.py",
                },
                {"item": "I03", "keep": False, "why": "wrong", "reason": "no such code"},
            ]
        },
    )

    text = worker_md(record)

    assert "## Output" in text
    assert "- I02: keep (valuable, critical): checked auth.py" in text
    assert "- I03: drop (wrong): no such code" in text


def test_the_markdown_for_wordings_and_groups_lists_them() -> None:
    rephraser = _record(
        name="rephrase",
        report=None,
        output={"wordings": ["List every bug in auth.py", "Check auth.py for bugs"]},
    )
    merger = _record(
        name="merge/1",
        report=None,
        output={"groups": [{"title": "Bad pipe", "members": ["f1", "f3"]}]},
    )

    assert "- List every bug in auth.py" in worker_md(rephraser)
    assert "- Check auth.py for bugs" in worker_md(rephraser)
    assert "- Bad pipe: f1, f3" in worker_md(merger)


def test_the_markdown_for_anything_else_is_a_json_block() -> None:
    record = _record(output={"surprise": {"nested": [1, 2]}})

    text = worker_md(record)

    expected = json.dumps({"surprise": {"nested": [1, 2]}}, indent=2)
    assert f"```json\n{expected}\n```" in text


def test_the_markdown_for_a_failure_shows_the_failure_as_the_status() -> None:
    record = _record(output=None, report=None, failure="JobFailed: the coder crashed")

    text = worker_md(record)

    assert "- status: JobFailed: the coder crashed" in text
    assert "## Output\n\n(none)" in text


def test_no_report_means_no_report_section() -> None:
    text = worker_md(_record(report=None, session_id="", duration_sec=None))

    assert "Worker's own report" not in text
    assert "## Output" in text
    assert "- session id: (unknown)" in text
    assert "- duration: (unknown)" in text


def test_a_prompt_with_backtick_fences_gets_a_longer_fence() -> None:
    prompt = "Show this:\n```python\nprint('x')\n```\nand ````\nfour\n````\ndone"
    text = worker_md(_record(prompt=prompt))

    # the longest run inside the prompt is 4 backticks, so the fence is 5
    assert f"## Prompt\n\n`````\n{prompt}\n`````" in text
    assert text.rstrip().endswith("`````")


def test_the_prompt_field_says_af_adds_submission_instructions() -> None:
    description = WorkerRecord.model_json_schema()["properties"]["prompt"]["description"]

    assert "exactly as this workflow built it" in description
    assert "af adds the submission instructions after it" in description


def test_a_prompt_with_a_short_fence_gets_a_fence_of_four() -> None:
    prompt = "before\n```\ninside\n```\nafter"

    text = worker_md(_record(prompt=prompt))

    assert f"````\n{prompt}\n````" in text
