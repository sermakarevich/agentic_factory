"""The article activities: the topics listed, the run's folder made (and
its topic folder when that is new), a section's materials file read. Each
fails at once on a bad input, no retry: another try meets the same input."""

from pathlib import Path

from article.contract import Found
from article.run import Article, located_dir
from temporalio import activity
from temporalio.exceptions import ApplicationError

from distill.topics import create_topic, existing_topics, validate_topic


@activity.defn
async def list_topics(root: str) -> list[str]:
    """The research_topics folders under `root`, sorted: what the structure
    job may pick a topic from; refused when there are none."""
    topics = existing_topics(Path(root))
    if not topics:
        raise ApplicationError(
            f"no research_topics folders under {root}/", type="BadTopic", non_retryable=True
        )
    return topics


@activity.defn
async def locate_article(article: Article) -> str:
    """The topic folder created when it is new (from the structure's title
    and description, as `ai add topic` makes it), checked as the child
    distill runs check it, then the article's folder made with its
    research/ and the sketch, refused when it holds an earlier run's files
    (the author's own prep there is fine): its absolute path."""
    root = Path(article.request.root)
    try:
        if article.structure.topic_desc.strip() and not (root / article.topic).is_dir():
            create_topic(
                root, article.topic, article.structure.topic_desc, article.structure.topic_title
            )
        validate_topic(article.topic, root)
    except ValueError as error:
        raise ApplicationError(str(error), type="BadTopic", non_retryable=True) from error
    try:
        return str(located_dir(article.folder, article.request.sketch))
    except ValueError as error:
        raise ApplicationError(str(error), type="BadFolder", non_retryable=True) from error


@activity.defn
async def read_materials(path: str) -> Found:
    """The materials at `path`, validated as the research job wrote them."""
    try:
        return Found.model_validate_json(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ApplicationError(
            f"materials file {path} cannot be read: {error}",
            type="BadMaterials",
            non_retryable=True,
        ) from error
