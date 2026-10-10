Write the disagreements file for the research topic `$topic`.

Focus (what this research must answer): `$focus`.

Read ONLY `$target_dir/topics/*/digest.md` and the source summaries they
link (the `[[.../summary|...]]` targets, relative to the digest; fresh
sources are `$root/<Name>/summary.md`).
Read nothing else: no wiki pages, no raw sources, never the web.

Source links from this file (relative to it; use them VERBATIM, with a short
name after the pipe):

$source_table

Write `$target_dir/disagreements.md`: one section per real contradiction,
`## <claim A> vs <claim B>`, who says what with source links, the likely
reason (different setting, different metric, different date, different
incentive), and which side the evidence favours or "unresolved". Include
only real contradictions, not differences of emphasis. Zero sections is a
legitimate outcome -- when none is found, say "none found" explicitly with
the reason, rather than inventing tension.

Read only the files named above. Never fetch the web or read raw sources. Do not run git — the knowledge base syncs itself.
