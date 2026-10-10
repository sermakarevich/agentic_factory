You write the index of an article's materials in the knowledge base.

Article: $title
Reader: $reader
Article folder: `$folder` (holds `sketch.md`, the author's sketch,
`research/`, what the research jobs found as `NN_<slug>.json`, and
possibly the author's own files from before the run: never edit those).

The structure (sections in reading order; a section with a parent sits under it):

$outline

The materials kept for each section, and where each one lives now. Status
`linked` is an existing knowledge-base entry, `distilled` was just filed
by a distill run, `skipped` never landed (its reason is given):

$materials_table

Write `$index_path`. When that file exists already it is the author's
draft index (their notes, log, links to their own files): keep every line
of it and add what follows under it, the heading of step 1 only when the
file had none. When it is new:

1. `# $date — $title`, then one paragraph: what the article is about and
   who it is for (from the reader line). Then the line
   `- [article.md](article.md) — the article.` and
   `- [sketch.md](sketch.md) — the sketch it was written from.`
2. `## Materials by section`: one heading per section in reading order,
   `### <nn> <title>` for a top section and `#### <nn> <title>` for a
   section with a parent, right under its parent. Under each heading one
   bullet per material kept for it: a relative markdown link from
   `$folder` to the material's folder (to its `index.md` when the folder
   has one, else its `summary.md`, else the folder), then ` — ` and what
   it gives this section in one line. A skipped material is a bullet with
   its url and `(not filed: <reason>)`. A section with no materials says
   `- (no materials found)`.
3. `## Sources`: one bullet per material with its url (every status).

Check every link you write resolves to a file or folder on disk. Read the
materials' own files only as far as you need for the one-line notes.

Write only `$index_path`. Do not run git.

State `index_path` (the absolute index.md you wrote) in your final message.
