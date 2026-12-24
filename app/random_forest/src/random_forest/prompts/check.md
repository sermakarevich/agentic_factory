Check the rare items below against the task, then vote on each one.

The task:

<task>
$task
</task>

The rare items, with how many trees returned each one:

$rare_items

The common and earlier rare items, for context:

$common_items

For each rare item, verify it yourself against the available material and
the task, then vote. Being rare is not evidence against an item: a rare
item is often a subtle fact, risk or perspective that other trees missed.

State `votes`, one per rare item:

- `item`: the item's id.
- `keep`: true to keep it, false to drop it. This is your decision. Keep
  only with `why` `valuable`; drop with one of the other four `why`
  values.
- `why`: one of
  - `valuable`: valid, relevant and adds real signal the other trees missed (only with keep);
  - `wrong`: factually false or contradicts the evidence;
  - `out_of_scope`: valid, but not what was asked for;
  - `duplicate`: a common item or another rare item says it already; name it in `duplicate_of`;
  - `weak`: trivial, vague or unsupported filler that does not earn a place in the answer.
- `importance`: when `keep` is true, your own estimate of how critical the
  item is to the whole answer (`critical`, `important` or `minor`); null or
  omitted when `keep` is false.
- `duplicate_of`: the id of the item that says it already; only for
  `duplicate`, empty otherwise. It may only name a common item or a rare
  item listed above this one. Of two copies, the first one is judged on its
  own merit: never call the first a duplicate of the second.
- `reason`: one or two sentences with the evidence or reasoning.

Vote on every rare item once. Work alone in the current folder: change no
file, make no external or repository changes, and ask nobody. If you run
anything to verify a point, use a new temporary folder and leave nothing
behind here.
