Check the rare items below against the task, then vote on each one.

The task:

<task>
$task
</task>

The rare items, with how many trees returned each one:

$rare_items

The common items, by title, for context:

$common_titles

For each rare item, check it yourself against the material in the folder,
then vote. Being rare is not evidence against an item: a rare item is
often one that is easy to miss.

State one vote per rare item:

- `item`: the item's id.
- `keep`: true to keep it, false to drop it. This is your decision.
- `why`: one of
  - `easy_to_miss`: right, but the other trees overlooked it;
  - `wrong`: not true;
  - `out_of_scope`: true, but not what was asked for;
  - `duplicate`: a common item or another rare item says it already; name it in `reason`;
  - `opinion`: a matter of taste.
- `reason`: one or two sentences with the evidence.

Vote on every rare item once. Work alone in the current folder: change no
file, run no git command that changes anything, and ask nobody. To try
something out, work in a new temporary folder and leave nothing behind
here: no scripts, no caches (run Python with `-B`).
