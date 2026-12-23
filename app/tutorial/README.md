# tutorial app

A topic into numbered chapters: a designer job plans the tutorial and writes the specs, writers write every chapter in parallel, reviewers loop each chapter until it passes (bounded rewrites), and a finish job makes the index.

Workflow: `runners/temporal_agentic_factory/src/temporal_agentic_factory/workflows/tutorial/` in the runner package; start it with `af run tutorial <topic>` (see the root README).

```mermaid
flowchart TD
    req["TutorialRequest<br/>topic, level, formats, review_rounds"] --> name{"name given?"}
    name -->|"no"| namejob["name job (designer)<br/>structured folder name"]
    name -->|"yes"| loc
    namejob --> loc["locate_tutorial activity<br/>make folder + specs/"]
    loc --> design["design job (designer)<br/>structured plan + specs"]
    design --> gate{"plan_problems clean?"}
    gate -->|"no"| bad["fail: BadPlan<br/>before any writer runs"]
    gate -->|"yes"| fan["chapters × all — parallel gather"]
    fan --> write["write job (writer)"]
    write --> review["review job (reviewer)<br/>structured passed / problems"]
    review -->|passed| done["chapter done"]
    review -->|"problems, rewrites left"| rewrite["rewrite job with problems"]
    rewrite --> write
    review -->|"no rewrites left"| failed["chapter failed<br/>problems kept, others continue"]
    done --> fin
    failed --> fin["finish job (designer)<br/>consistency pass + index.md"]
    fin --> out["return TutorialOutcome<br/>per-chapter status + fixes + spend"]
```

Each chapter loops write → review → rewrite on its own; a failed chapter
never blocks the others, and the finish job runs regardless.
