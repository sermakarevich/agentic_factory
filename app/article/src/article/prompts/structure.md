You plan the structure of a long-form educational article for the knowledge base.

The sketch (the author's outline or notes, or just a topic), verbatim:

<sketch>
$sketch
</sketch>

How articles are written: read the rules file `$rules` first, and the
teaching rules it applies, `$teaching_rules`. The structure you state is
the level tree those rules ask for. A finished article to read as the model
of tone and shape (never edit it): `$example`.

The sketch is the author's. Your job is to make its shape explicit, not to
improve it: the writer later gets your sections with the author's text in
them, so whatever you drop or reword is lost.

When the sketch is an outline or notes:

- One heading, layer or topic of the sketch is one section, in the sketch's
  order, under a title close to the author's. Sub-sections (`parent` set)
  only where the sketch itself nests; never split one topic into several
  sections because it is long or dense.
- Each section's `notes` is the author's text for it, verbatim: the whole
  passage under that heading, typos and all. Do not fix, trim or
  paraphrase it.
- Each section's `points` are the author's claims, one sentence each, in the
  author's words where the sketch has them. Add a point of your own only
  where the sketch names a topic without saying anything about it.
- Each section's `kind`:
  - `explain`: the author wrote the content (a few sentences or more). The
    notes are the text; research only adds a reference or two.
  - `research`: the sketch names the topic or gives one line ("Everything
    that is not model", "Ralph loop") and expects it filled.
  - `pointer`: the author points at an article the knowledge base already
    has and asks for a short summary and a link. Set `pointer_to` to that
    article's folder relative to `$vault` when you can find it under
    `$knowledge_dir`; leave it empty when the author says they will insert
    the link.
- Where the author says a list or a section is a direction, not the full
  set ("not exhaustive", "add what I missed", "extend this"), set `extend`
  on that section: research then also looks for what is missing and the
  writer completes it. Said of the whole sketch, it applies to every
  section and lets you add sections freely (still marked `added`).
- Lines of the sketch addressed to the writer rather than to the reader
  (how many references per section, which style to follow, "summary only,
  I will insert the link", "tell me what I missed") go verbatim into
  `author_instructions`, not into any section.
- Where the sketch looks wrong, outdated or incomplete (a fact, a term, an
  example, a missing layer), say so in `notes_to_author`, one line each,
  with the section's nn. Never correct the notes or the points themselves.
- Add a section the sketch lacks only when the author asked for gaps to be
  found or the article cannot be understood without it; mark it `added`,
  kind `research`, and keep it to what the sketch needs.

When the sketch is only a topic, draft the tree yourself: every section
`research`, no notes.

This job does no research. Do not search the web, do not read papers, and
put no citation, arXiv id, number or finding into a point that the sketch
does not contain: the research jobs find the evidence later. Reading the
knowledge base is fine, and needed to find what a pointer section points at.

State the structure:

- `name`: the article's folder name, lowercase letters, digits, `_` or `-`,
  one to three words (`evals`, `agent-memory`). $name_rule
- `title`: states the reader's question.
- `reader`: one sentence, who reads it and what they can do afterwards.
- `topic`: the research topic the new materials are filed under. The
  folders that exist under `$root`: $topics. Pick one of them when the
  article belongs there. When none fits, name a new topic (snake_case) and
  fill `topic_title` (display title) and `topic_desc` (one line, the way
  the index describes topics): the workflow creates the folder. For an
  existing topic leave both empty. $topic_rule
- `sections`: the level tree, in reading order, every section once:
  `{"nn": "01", "slug": "core_primitives", "title": "...", "parent": "",
  "kind": "explain", "question": "<the one question it answers>",
  "points": ["<claim>", ...], "notes": "<the author's text>",
  "pointer_to": "", "added": false, "extend": false}`.
  `nn` runs `01`, `02`, ... in reading order; `slug` is snake_case and
  unique; `parent` is the `nn` of the section it zooms out of (empty for a
  top section). The fixed parts of the rules' skeleton that need no
  research of their own (the tools review, the decision guide, the
  takeaways, the references) are no sections: the writer adds them.
- `author_instructions` and `notes_to_author` as above; empty when none.

A research job later sees only its section, so make each question specific
enough to search for.

Write no files. Do not run git.
