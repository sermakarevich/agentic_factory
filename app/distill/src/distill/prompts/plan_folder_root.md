2. The entry lives directly under the topic folder $root, chosen up
   front: <research_dir> is $root/<PascalName> and the slug is <PascalName>.
   Do NOT ask where the entry lives.
   - Provenance-first rule (BEFORE deriving any folder name): search
     $root/*/source/source.md for a `Source:` line that equals this run's
     input ($url, exact string match). If one exists, this is a re-run:
     reuse that folder no matter what slug this run would have derived,
     refresh <research_dir>/source/source.md from $source_md, state
     (step 5) that folder's absolute path and its basename as the slug, and
     continue. No question. Only when no such entry exists, derive
     <PascalName> from the title.
   - Folder-exists rule. If $root/<PascalName> already exists with a
     source/source.md whose `Source:` line differs, or one that is missing
     or unreadable, it belongs to another entry: ask a human: run
     `ask_human ask "This folder already exists for another source.
     Overwrite it, reuse it, or choose a new folder?"
     --agent-id distill-plan --context "$url"`.
     It blocks until the human answers and prints the answer on stdout;
     follow that answer. Never guess, never overwrite an existing folder.
   - macOS rule: the filesystem is case-insensitive, so $root/Livekit and
     $root/LiveKit are the same folder. A slug that differs only in case
     from an existing folder is the case above, not a new folder.
   - Never put the entry under $root/research/: that folder holds the
     research runs, not entries.