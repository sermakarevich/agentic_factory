import html
import re
import urllib.parse
from pathlib import Path

from distill.contract import SourceKind
from distill.settings.load import settings
from distill.sources.cli import run
from distill.sources.detect import ARXIV_ID_RE
from distill.sources.http import get
from distill.sources.source import Source, SourceError


def fetch(url: str, work_dir: Path) -> Source:
    """Download the PDF into `work_dir` and extract markdown with pdfparse."""
    body, _ = get(_pdf_url(url))
    work_dir.mkdir(parents=True, exist_ok=True)
    path = work_dir / "source.pdf"
    path.write_bytes(body)
    text = extract_pdf_text(path, work_dir)
    title = _arxiv_title(url) or pdf_title(path, text)
    return Source(url=url, kind=SourceKind.pdf, title=title, text=text, tool="pdfparse")


def extract_pdf_text(staged: Path, work_dir: Path) -> str:
    """pdfparse markdown for one staged PDF; figures land under work_dir/images
    with portable `../images/` links (valid from source/chunks/ in the entry)."""
    images = work_dir / "images"
    text = run(["pdfparse", "parse", str(staged), "--images", str(images)], what="pdf text")
    return _portable_image_links(text, images)


def _portable_image_links(text: str, images: Path) -> str:
    """Absolute figure paths become `../images/` links portable to the entry."""
    return text.replace(str(images), "../images")


def pdf_title(path: Path, text: str) -> str:
    """First non-empty markdown line (heading marks stripped), else the file name."""
    first = next((line.strip() for line in text.splitlines() if line.strip()), path.name)
    first = first.lstrip("# ").strip() or path.name
    return first[: settings.fetch.title_chars]


def _pdf_url(url: str) -> str:
    """arXiv abs/html links point at the PDF; other URLs are used as given."""
    match = ARXIV_ID_RE.search(url)
    if match is not None:
        return f"https://arxiv.org/pdf/{match.group(1)}"
    return url


def _arxiv_title(url: str) -> str:
    """Title from the arXiv API for arXiv links; "" for other URLs or on failure."""
    match = ARXIV_ID_RE.search(url)
    if match is None:
        return ""
    query = urllib.parse.urlencode({"id_list": match.group(1)})
    try:
        body, _ = get(f"https://export.arxiv.org/api/query?{query}")
    except SourceError:
        return ""
    found = re.search(r"<entry>.*?<title>(.*?)</title>", body.decode("utf-8", "replace"), re.DOTALL)
    if found is None:
        return ""
    return " ".join(html.unescape(found.group(1)).split())[: settings.fetch.title_chars]
