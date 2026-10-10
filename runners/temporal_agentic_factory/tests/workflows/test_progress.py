from temporal_agentic_factory.workflows.progress import KEEP, appended


def test_a_line_is_appended_with_its_stamp() -> None:
    assert appended("", "10:00:01", "fetching x") == "- 10:00:01 fetching x"
    two = appended("- 10:00:01 fetching x", "10:00:05", "planning")
    assert two == "- 10:00:01 fetching x\n- 10:00:05 planning"


def test_the_oldest_lines_go_past_the_limit() -> None:
    details = ""
    for n in range(KEEP + 5):
        details = appended(details, "t", f"line {n}")
    lines = details.splitlines()
    assert len(lines) == KEEP and lines[0] == "- t line 5" and lines[-1] == f"- t line {KEEP + 4}"
