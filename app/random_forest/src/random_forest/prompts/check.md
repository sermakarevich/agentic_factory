Check the rare items below against the task, then vote on each one.

The task:

<task>
$task
</task>

The rare items, with how many trees returned each one:

$rare_items

The common items, for context:

$common_items

For each rare item, check it yourself against the material in the folder,
then vote. Being rare is not evidence against an item: a rare item is
often one that is easy to miss.

State `votes`, one per rare item:

- `item`: the item's id.
- `keep`: true to keep it, false to drop it. This is your decision. Keep
  only with `why` `easy_to_miss`; drop with one of the other four `why`
  values.
- `why`: one of
  - `easy_to_miss`: right, but the other trees overlooked it (only with keep);
  - `wrong`: not true;
  - `out_of_scope`: true, but not what was asked for;
  - `duplicate`: a common item or another rare item says it already; name it in `duplicate_of`;
  - `opinion`: a matter of taste.
- `duplicate_of`: the id of the item that says it already; only for
  `duplicate`, empty otherwise. It may only name a common item or a rare
  item listed above this one. Of two copies, the first one is judged on its
  own merit: never call the first a duplicate of the second.
- `reason`: one or two sentences with the evidence.

Vote on every rare item once. Work alone in the current folder: change no
file, run no git command that changes anything, and ask nobody. To try
something out, work in a new temporary folder and leave nothing behind
here: no scripts, no caches (run Python with `-B`).
