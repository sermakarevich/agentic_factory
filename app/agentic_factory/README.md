# agentic_factory app — job, llm and judge core

The core domain: one headless coder run (the job), the llm step (one prompt to a model) and the judge step (typed questions, scored answers). Harnesses per coder CLI live under `job/coders/` (`claude/`, `opencode/`, `codex/`, `agy/`, `pi/`); this package owns sessions, submission, usage, the ledger and the callbacks every run reports through.

Workflow: `runners/temporal_agentic_factory/src/temporal_agentic_factory/workflows/job/`, `workflows/llm/` and `workflows/judge/` in the runner package; start a job with `af run job "<prompt>"` (see the root README). The mermaid below is the job workflow; the llm and judge steps are single activities of the same shape (call → result/failure), composed inside other workflows.

```mermaid
flowchart TD
    req["Job request<br/>job + optional output schema"] --> ses{"session_id already set?"}
    ses -->|"yes"| ask["ask_for_submission activity<br/>save schema, prompt demands submit"]
    ses -->|"no"| sessA["create_session activity<br/>coder names the session"]
    sessA --> ask
    ask --> exec["execute_job activity — coder queue<br/>one try: spawn coder, stream events,<br/>heartbeat, compaction watch, usage read-back"]
    exec -->|"retryable failure, attempts left"| exec
    exec --> ran{"ran OK?"}
    ran -->|"final failure"| fail["JobOutcome with synthesized<br/>failed report — no submission read"]
    ran -->|"ok"| read["read_submission activity"]
    read -->|submitted| rec["record_job activity<br/>write store row"]
    read -->|"nothing submitted"| rem{"reminders left?"}
    rem -->|"yes"| rjob["reminder job, same session<br/>execute_job on coder queue"]
    rjob --> read
    rem -->|"no"| rec
    fail --> rec
    rec --> gate{"output schema requested<br/>and result/output missing?"}
    gate -->|"yes"| raise["raise typed failure<br/>outcome attached"]
    gate -->|"no"| done["return JobOutcome"]
```

Retries are Temporal's, per `[job_activity]`: exponential backoff, a
rate-limit reset overrides the delay, non-retryable failures
(`CoderNotFound`, `StructuredOutputNotStated`, ...) stop at once. A missing
submission earns up to `[job_workflow] submit_reminders` follow-up tries in
the same session; the workflow still returns the outcome (report `None`)
when none lands, unless an output schema was requested.
