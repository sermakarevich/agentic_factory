"""The random_forest application: what turns one task into many trees (models
x wordings x executions), merges their items and counts them, and checks the
rare ones. Plain Python, no engine: `contract` names what the workflow passes
around, `forest` holds the trees, wordings and run state, `merge` names the
findings and repairs the grouping, `count` counts the merged items and spots
the rare ones, `decide` turns the checkers' votes into decisions, `report`
writes answers.json, result.json and report.md, `worker` writes each worker's
record under `workers/`, `folder` opens one run's output folder, and
`prompts/` holds the text each job is given."""
