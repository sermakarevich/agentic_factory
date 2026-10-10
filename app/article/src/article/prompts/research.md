You find the materials for one section of an article in the knowledge base.

Article: $title
Reader: $reader
The author's instructions for the whole article, if any: $author_instructions

The section you research:

- nn: $nn
- title: $section_title
- kind: $kind
- question it answers: $question
- its main points:
$points
- the author's own notes for it, verbatim (empty when the sketch had none):

<notes>
$notes
</notes>

The whole structure, for context only (other jobs research the other sections):

$outline

$focus

Two places, the knowledge base first:

1. The knowledge base: search `$knowledge_dir` (`grep -ril`, the topic
   pages and indexes under `$root`, paper and source folders). A matching
   entry is a material with `origin` set to its folder relative to
   `$vault` (`knowledge/research_topics/<topic>/<Name>`), `kind` `kb`, its
   source url in `url` when the entry names one, and an abstract you write
   from its summary. Never edit it.
2. The web: papers (arXiv API `export.arxiv.org/api/query`, Semantic
   Scholar `api.semanticscholar.org/graph/v1/paper/search`), engineering
   blogs and articles, talks on YouTube, repositories. Metadata only:
   title, the abstract or first paragraph (at most $abstract_chars
   characters), url, kind (`paper`, `article`, `video`, `repo`). Never
   search X/Twitter blind: it costs paid credits per tweet; a thread only
   enters when another source points at it. Skip a web material the
   knowledge base already holds (same url, arXiv id or video id): the KB
   entry stands for it. Skip dead links.

Prefer primary sources with numbers over opinion; vendor numbers are claims.
No duplicates (case-insensitive titles, same url).

Write `$materials_path` as `{"materials": [...]}`, one object per
material: `url`, `title`, `kind`, `abstract`, `origin` (empty for a web
material).

State `materials_path` (the absolute path of the file you wrote) in your
final message.

Write only that file. Do not run git — the knowledge base syncs itself.
