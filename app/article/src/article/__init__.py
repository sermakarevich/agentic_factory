"""The article application: what turns a sketch or a topic into a researched
article under knowledge/media/<date>-<name>/. Plain Python, no engine:
`contract` names what the workflow passes around, `structure` checks the
structure job's outline, `grade` turns the judge's answers into the kept
materials, `run` holds where a run lands and its state, `prompts/` holds the
text each job is given."""
