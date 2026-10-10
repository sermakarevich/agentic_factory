You are writing a short post for X (Twitter) about "$title" ($url), in the
author's voice, for the author to review and post.

Run work dir (absolute): $work_dir

1. Read $research_dir/summary.md, $research_dir/digest.md and
   $research_dir/critical_thinking.md (never the source or the web). The
   first two hold the facts; the third holds the view: what is new, what
   the evidence supports, what it changes, the verdict. Then read three or
   four of the author's own recent posts under $x_posts (the newest files)
   to match their voice: plain words, short lines, a numbered or bulleted
   list when the content is a list, a personal angle when there is one, no
   hype.

2. Write $research_dir/x_post.md:
   - Backlink line: > [[index|Wiki]] | [[summary|Summary]] | [[digest|Digest]]
   - Heading: # $title — X post
   - ## Post: the short post, ready to paste, at most 280 characters. The
     rules below come from the knowledge base topic
     `research_topics/x_audience_growth` (the 2026 ranker write-ups and the
     growth playbook); follow them:
     - a post is the source's core idea, explained in short, plus the
       author's view of it: not a list of facts and not one war story
       from inside the source. A reader must be able to say in one
       sentence what the source says and what the author thinks of it.
       Build it in this order:
       1. the core idea, one line, as a plain opening a stranger can
          follow: "Interesting read on <subject> from <who, and what they
          are in a few words>, suggesting <the idea>". Who wrote it is
          named and glossed the first time ("Latent Thoughts, a blog on
          building AI agents"), never a bare name the reader would have to
          look up. Then the idea itself, in plain words: what the source
          says as a whole (a method for X, a model that does Y, a study
          showing Z). Never "I read a paper about" with no idea in the
          line, never a side number or anecdote in its place;
       2. the explanation, 1 to 3 lines: how the idea works or why it
          holds, from summary.md (for a method: its steps or its unit of
          work; for a model: what it does differently; for a study: what
          was measured). Enough that a reader who stops here has
          understood the source's point;
       3. the take, 1 to 2 lines: what it means and why it matters, taken
          from critical_thinking.md (what is new, what it changes, the
          verdict), written as the author's own view, not as a report
          ("this says RL scale, not model size, is the lever now");
       4. the evidence, at most 1 to 2 lines: the one fact or number that
          carries the take, with its comparison or its meaning in the same
          line ("80.1 on Terminal Bench, 8 points behind Kimi K3"), never
          a bare number. From the summary or digest, as stated. A war
          story from the source (what went wrong for the authors) belongs
          here, as support, when it carries the take;
       5. the closing line: an honest question or an opinion people can
          argue with, that follows from the take.
       A caveat the critical thinking raises (self-reported numbers, not
       reproduced, vendor claim) belongs in the post when it changes how
       the reader should weigh the claim; one short line.
     - cut rather than list: three facts that serve the take beat six that
       do not. Checklists and step lists are good when the source is a
       method; a scoreboard of numbers is not a post;
     - readable by someone outside the field: the author's followers are
       not all engineers. Keep the real names (the model, the benchmark,
       the method) and add what each is in a few words the first time:
       "Terminal Bench 2.1, real tasks in a command line: Beam 80, Kimi
       K3 88", "a sparse MoE, a model that uses only part of its weights
       per word". Never replace a name with a vague description ("a test
       where it fixes bugs"): the name is what readers search for and
       what experts check. Abbreviations are fine when they are the name
       (RL, MoE, GPU); spell out the rare ones. Make a number concrete
       with another number in the same units (a cost, a time, a score
       next to the score it is compared with), the way the author's own
       posts do;
       the explain-it-to-a-friend test: the post should make sense read
       aloud to someone who does not follow AI;
     - no analogies or metaphors ("like a hospital that wakes up the right
       doctors"): they read as machine-written. Say the plain thing
       instead ("uses only 23B of its 501B parameters per word, so each
       answer costs less to compute");
     - the take must be a claim the source or critical_thinking.md makes,
       in their strength: never sharpen "not only X" into "not X", never
       attach a cause the source does not give ("if that holds, the lesson
       is..." must follow from the hook's own claim). "Why this angle"
       quotes the sentence the take rests on;
     - the post ends with the source link $url on its own last line, so
       the author pastes it as one piece (the growth playbook puts links
       in a reply to protect reach; the author chose a ready-to-paste
       post instead). X counts a link as 23 characters whatever its
       length: count it that way in the limits below;
     - no hashtag, or one niche hashtag at most, on its own last line;
     - positive, constructive tone; no all caps, no rage bait, no
       "like if / repost if" bait, nothing that reads as an ad: those are
       filtered;
     - write like the author talks; no generic AI-sounding phrases
       ("delve", "game-changer", "in today's fast-paced world");
     - plain text only: no headings, bold, tables or code fences; bullets
       are plain `-` lines or `1.` `2.` lines.
   - ## Long version: the same post expanded to at most $post_max_chars
     characters (longer posts earn dwell time; the author chooses). Same
     hook and take, more of the reasoning and evidence, the same rules;
     its first 280 characters must stand on their own because X folds the
     rest behind "Show more".
   - ## Reply: one line naming the source (authors or site, year), for
     the author to post under it when they want to.
   - ## Media: one line: a figure, table or screenshot from the source worth
     attaching (name it as the digest does), or "none".
   - ## Why this angle: 2–3 lines on why this take and this evidence were
     chosen over the rest of the source, so the author can pick another;
     the first line states the source's core idea in one sentence and
     quotes the post's line that carries it.

Do not run git.
