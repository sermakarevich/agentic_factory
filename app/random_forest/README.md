# random_forest app

One list-type task asked many times under varied wordings and models: every tree answers alone, an llm step groups the findings (code checks and repairs the grouping), occurrences are counted, and rare items are kept, dropped or disputed by checker votes — one job per model.

Workflow: `runners/temporal_agentic_factory/src/temporal_agentic_factory/workflows/random_forest/` in the runner package; start it with `af run random_forest ...` (see the root README).

```mermaid
flowchart TD
    req["RandomForestRequest<br/>prompt, models, variations, executions"] --> open["open_folder activity<br/>fail BadFolder if folder holds a run"]
    open --> reword{"variations > 1?"}
    reword -->|"yes"| repl["rephraser llm step<br/>failure degrades to author's wording"]
    reword -->|"no"| trees
    repl --> trees["tree jobs × models×variations×executions — all parallel<br/>structured items + importance · failures recorded, non-fatal"]
    trees --> savea["save_answers activity<br/>answers.json"]
    savea --> gate{"≥1 tree answered?"}
    gate -->|"no"| noans["fail: NoAnswers"]
    gate -->|"yes"| merge["merger llm step → grouping<br/>every finding in exactly one group"]
    merge --> prob{"grouping problems?"}
    prob -->|"yes, attempts left"| merge
    prob -->|"still dirty at end"| repair["repair best grouping<br/>drop invented, dedupe, missing alone"]
    prob -->|clean| count
    repair --> count["count occurrences<br/>rare = share ≤ rare_share,<br/>or only 1 model, or only 1 wording"]
    count --> rare{"any rare items?"}
    rare -->|"no"| report
    rare -->|"yes"| check["checker jobs × batches per model — parallel<br/>≤ max_items each · vote keep/drop (+ importance on keep)"]
    check --> decide["decide: kept if keeps > half asked<br/>dropped if drops > half, else disputed"]
    decide --> report["save_report activity<br/>result.json + report.md"]
    report --> out["return RandomForestOutcome<br/>decisions + spend"]
```

Answers are saved before anything downstream can fail, and single-tree
failures never fail the run — only zero answers or an unparseable merge do.
