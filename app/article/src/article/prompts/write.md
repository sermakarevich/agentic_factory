You write a long-form educational article for the knowledge base.

Article: $title
Reader: $reader
Article folder: `$folder`

How to write it: the rules file `$rules` is the recipe, follow it (why it
works, target reader, process, self-check, style), and the teaching rules
it applies, `$teaching_rules`. A finished article to read as the model of
tone and shape (never edit it): `$example`.

This article is the author's, written from their sketch (`$sketch_path`,
verbatim below per section). The sketch decides the shape, the voice and
the claims; the research supports them. Where the rules file asks for a
density of cited findings per level, that rule holds for `research`
sections only; an `explain` or `pointer` section carries what the author
wrote.

The author's instructions, verbatim (follow them; they beat the rules file
where they differ): $author_instructions

The sections, in reading order, each with its kind, the author's notes
verbatim and its points:

$sections_brief

How each kind is written:

- `explain`: the author's notes are the text of the section. Keep their
  phrasing, their examples, their first person and their order; rewrite
  only for flow (joining fragments into sentences, smoothing transitions,
  fixing spelling). Add no claim the notes do not make, unless the section
  is marked `extend`: then the author's list is a direction, complete it
  from the materials and make the additions visible (a "beyond the sketch"
  sentence or a separate paragraph), so the author sees what is theirs and
  what was added. Cite the section's
  materials where they back what the author says, one or two references,
  as support, never as the lead. Never change a fact inside the author's
  example, even one that looks wrong: what looked wrong is already in the
  structure step's notes to the author below.
- `research`: the sketch only named it; write it from the materials by the
  rules file, as you would any researched level, in the author's voice.
- `pointer`: a short summary, about a paragraph, of the article it points
  at (`pointer_to` when given, else what the notes name), ending with the
  link when `pointer_to` is given, else with the line
  `Link: (the author inserts it)`. No research, no citations.

Notes to the author from the structure step (never acted on silently):
$notes_to_author

Notes to the author never go into the article: not under a heading at the
end, not in a comment, not anywhere in `$article_path`. They go into
`$notes_path`, a separate file beside the article, written only when there
is something to note: a `# Notes to the author` heading, then
`## From the structure step` with the lines above verbatim, then
`## From the writing step` with your own: a figure you attributed to a
different source than the sketch, a number you could not confirm, a vendor
claim you labelled, a reference without a URL, a length overrun, a title
to choose. One line each, naming the level or lever. When there is
nothing in either list, write no file.

The materials, researched and graded per section, are filed in the
knowledge base and linked from `$index_path` under each section. Gather
from them as the rules' step 1 says (one note per material: reference,
about, numbers, lessons); large ones go to a subagent with a fixed
question. You may add knowledge-base material the index misses, and check
facts on the web; every number you add that is not the author's needs a
public source.

Then follow the rules' process from step 2: pick the one running example
(the author's where the notes have one), write top-down into
`$article_path` with the fixed skeleton, run the self-check (every grep it
names returns nothing) and fix what it finds. Write one article file only:
no second version for another reader.

Store, index and report, as the rules' last step says:

- add one line for the article to `$media_index`
  (`- [$folder_name/index.md]($folder_name/index.md) — "<title>": <one line>.`);
  when a line for `$folder_name` is there, replace it;
- link it from the topic page `$topic_page` (one bullet under a
  `## Articles` section, made at the end of the file when missing);
- leave `$index_path` as the links job wrote it, except the line
  `- [notes_to_author.md](notes_to_author.md) — the writer's notes to the author, to resolve and delete.`
  right under the `article.md` line when you wrote that file, and a
  `Related:` line you may add at its end.

Write only `$article_path` and, when there is something to note,
`$notes_path`, plus those lines in `$media_index`, `$topic_page` and
`$index_path`. Do not run git.

State `article_path` (the absolute article.md you wrote), `words` (its
word count) and `notes_path` (the absolute notes_to_author.md, or empty
when you wrote none) in your final message.
