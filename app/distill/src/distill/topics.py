import re
from pathlib import Path

_SNAKE_CASE_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def existing_topics(root: Path) -> list[str]:
    """Sorted names of the topic folders under `root`, hidden ones (`.obsidian`)
    left out; empty when unreadable."""
    try:
        entries = [
            path for path in root.iterdir() if path.is_dir() and not path.name.startswith(".")
        ]
    except OSError:
        return []
    return sorted(path.name for path in entries)


def validate_topic(value: str | None, root: Path) -> str:
    """Return the stripped topic, a folder under `root`, or raise ValueError
    naming what is wrong."""
    topic = (value or "").strip()
    if not topic:
        raise ValueError("input topic is required")
    if not _SNAKE_CASE_RE.match(topic):
        raise ValueError(
            f"input topic {topic!r} must be snake_case (lowercase letters, digits, underscores)"
        )
    if not (root / topic).is_dir():
        known = existing_topics(root)
        known_str = ", ".join(known) if known else "none found on disk"
        raise ValueError(
            f"input topic {topic!r} does not exist under {root}/ "
            f"(existing topics: {known_str}); "
            f'create one with `ai add topic {topic} --desc "<one line>"`'
        )
    return topic


def display_title(topic: str) -> str:
    """`ai_cost` -> `Ai Cost`: the title `ai add topic` derives from a name."""
    return " ".join(word.capitalize() for word in topic.split("_"))


def create_topic(root: Path, topic: str, desc: str, title: str = "") -> Path:
    """Make the topic folder the way `ai add topic` does: `<root>/<topic>/`,
    its page `<topic>.md` ("# Title", the one-line description, "## Papers")
    and a bullet in `<root>/index.md` (when that index exists). Returns the
    folder. A folder that exists already is left as it is."""
    if not _SNAKE_CASE_RE.match(topic):
        raise ValueError(
            f"topic {topic!r} must be snake_case (lowercase letters, digits, underscores)"
        )
    if not desc.strip():
        raise ValueError(f"topic {topic!r} needs a one-line description to be created")
    folder = root / topic
    if folder.is_dir():
        return folder
    title = title.strip() or display_title(topic)
    desc = desc.strip()
    folder.mkdir(parents=True)
    (folder / f"{topic}.md").write_text(f"# {title}\n\n{desc}\n\n## Papers\n", encoding="utf-8")
    index = root / "index.md"
    if index.is_file():
        text = index.read_text(encoding="utf-8")
        if text and not text.endswith("\n"):
            text += "\n"
        index.write_text(f"{text}- [[{topic}/{topic}|{title}]] — {desc}\n", encoding="utf-8")
    return folder
