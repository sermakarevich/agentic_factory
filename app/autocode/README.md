# autocode app

A feature spec into tested, committed code on a feature branch: requirements and failure cases first, a green baseline, tests proven red and hash-locked, implementation in dependency waves with fix loops, a review pass, and a final lint/typecheck/test gate — committing at every stage.

Workflow: `runners/temporal_agentic_factory/src/temporal_agentic_factory/workflows/autocode/` in the runner package; start it with `af run autocode ...` (see the root README).

```mermaid
flowchart TD
    req["AutocodeRequest<br/>repo, feature, spec"] --> branch["autocode_branch activity<br/>clean tree → feature branch"]
    branch --> reqjob["requirements job<br/>units with after-deps"]
    reqjob --> files1["check REQUIREMENTS.md exists · commit"]
    files1 --> failjobs["failure-case jobs × units — parallel<br/>check files exist · commit"]
    failjobs --> basel["baseline job → commands<br/>check: pre-existing suite green"]
    basel -->|"red"| basered["fail: BaselineRed"]
    basel --> scaffold["scaffold job · commit"]
    scaffold --> testjobs["test jobs × units + e2e — parallel<br/>no empty test folder · commit"]
    testjobs --> red["proven red: old tests green,<br/>new tests red · lock test hashes"]
    red --> waves["implementation waves by after-deps<br/>parallel within a wave · commit per unit"]
    waves --> impl["implement job (unit)"]
    impl --> lock{"locked tests unchanged?"}
    lock -->|"changed"| lockfail["fail: TestsChanged"]
    lock -->|"ok"| unitcheck["check unit tests"]
    unitcheck -->|"green"| nxt{"more units / waves?"}
    unitcheck -->|"red, fixes left"| fix["fix job, same session<br/>with failing output"]
    fix --> impl
    unitcheck -->|"red, attempts exhausted"| unitred["fail: UnitRed"]
    nxt -->|"more"| impl
    nxt -->|"done"| align["align job · full suite green?"]
    align -->|"red"| suitered["fail: SuiteRed"]
    align --> review["review job (review model)"]
    review -->|code findings| rfix["review-fix job · recheck · commit"]
    review -->|none, or tests-only| gate
    rfix --> gate["gate loop: lint + typecheck<br/>+ full suite + feature tests"]
    gate -->|"all green"| out["return Autocoded<br/>branch, commits, findings, spend"]
    gate -->|"red, fixes left"| gfix["gate-fix job with failing runs"]
    gfix --> gate
    gate -->|"red, attempts exhausted"| gated["fail: GateRed"]
```

Every coder job must verdict `done` (else `JobNotDone`); structured jobs
get same-session resubmits for invalid stated output. Review test findings
are never fixed — the test files are hash-locked — they ride along in the
outcome for the human.
