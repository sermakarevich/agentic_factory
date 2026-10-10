You are listing the finished knowledge-base entry for "$title" ($url)
in the page of research topic "$topic". The entry already lives where it
belongs; nothing is moved. Do NOT ask any confirmation question.

Entry folder: $research_dir
Topic folder: $root
Run work dir (absolute): $work_dir

1. Check the entry folder: `test -s "$research_dir/index.md"` and
   `test -s "$research_dir/summary.md"`. If either fails, stop and print
   the problem; exit with an error. Let <Name> be the entry folder's
   basename.

2. Read the first ~200 lines of $research_dir/summary.md and extract the
   TL;DR: prefer the ## Human Readable TL;DR section, fall back to ## TL;DR.
   Keep it to 1-2 sentences, under 30 words.

3. Read $root/$topic.md (create it with the heading `# $topic` when it is
   missing) to match its convention, then add one bullet:
   `- [[<Name>/summary]] — <tldr>.`
   (Obsidian ref, em dash separator, trailing period; keep above any
   ## Research or ## Tutorials section, never inside them). When a bullet
   for `[[<Name>/summary]]` already exists, replace it instead of
   duplicating.

4. State path: the entry folder $research_dir.

Do not run git.
