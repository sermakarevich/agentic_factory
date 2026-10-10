Write the hub index for the research topic `$topic`, run `$run`, under
the topic folder `$root`.

Topic slugs (space-separated): `$topic_slugs`. Lenses (space-separated): `$lenses`.
Focus (verbatim into the front-matter): `$focus`.

Read ONLY `$target_dir/*.md`,
`$target_dir/topics/*/digest.md`,
`$target_dir/lenses/*.md`, and
`$target_dir/sources.md`. Read nothing else:
no source folders beyond what those files say, no wiki pages, no raw
sources, never the web.

The ledger `$target_dir/sources.md` is already written and final (one row
per candidate the run considered; `processed` rows carry the link to the
entry folder, `in_kb` rows the link to the entry's origin, `unreachable`
rows the reason). Never edit it. Its rows:

$ledger

Write `$target_dir/index.md`: front-matter with `type: Research`, `title`,
`description` (one sentence), `generated` (`by: claude/<model-id>, at:
<ISO-8601 UTC>`), `focus` (verbatim), `topics` (the slugs), `lenses`,
`sources` counts (`processed`, `in_kb`, `unreachable`, counted from the
ledger), `runs` (a list; keep the rows an earlier index.md in this folder
had and append `{ at: $run, added: <processed this run> }`), and `tags`
(2-5 lowercase); then the body sections:

- `## How to work through this`: links `[[overview]]`, `[[digest]]`,
  `[[agreements]]`, `[[disagreements]]`, `[[open_questions]]` in reading order;
- `## Cross-cutting`: 3-6 bullets, each a claim with the sub-topic digest link
  it comes from;
- `## Lenses`: `| lens | for |` with `[[lenses/<lens>|<lens>]]` links;
- `## Sub-topics`: `| sub-topic | in one sentence | sources |` with
  `[[topics/NN-x/digest|Title]]` links and the source count;
- `## Sources`: `| source | kind | folder |`: one row per `processed` and
  `in_kb` ledger row, the `source` cell the ledger's `[title](url)`, the
  `folder` cell the ledger's `folder` or `origin` link copied VERBATIM
  (the links are relative to this file and resolve as written).

Every table has its `|---|` separator row right after the header, or it
does not render.

Register this run in the topic page `$topic_page` under a `## Research`
section: create the section right above `## Tutorials` if it is missing
(`## Tutorials` itself stays where it is), or at the end of the file when
there is no `## Tutorials`. Add one bullet:
`- [[research/$run/index|$run]] — <one-line description of this run's focus>`.
When a bullet for the same run already exists, replace it instead of
duplicating. That topic page is the only file outside `$target_dir` this
step may write.

State `index_path` (the absolute index.md you wrote) in your final message.

Read only the files named above. Never fetch the web or read raw sources. Do not run git — the knowledge base syncs itself.
