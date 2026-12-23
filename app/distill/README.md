# distill app

One source (web page or local `.pdf`/`.md`/`.txt`) into a knowledge-base entry: fetch and chunk the source, one wiki page per chunk, a summary, the three reader-level pages, and an index verified against the folder on disk.

Workflow: `runners/temporal_agentic_factory/src/temporal_agentic_factory/workflows/distill/` in the runner package; start it with `af run distill <url-or-path>` (see the root README).

```mermaid
flowchart TD
    req["DistillRequest<br/>url or local file"] --> fetch["fetch_source activity<br/>download + chunk"]
    fetch --> plan["plan job (workflow provider)<br/>structured EntryPlan: where it lands"]
    plan --> wiki["wiki page jobs × chunks — parallel gather<br/>one page per chunk"]
    wiki --> summary["summary job"]
    summary --> levels["reader-level jobs — parallel<br/>beginner · intermediate · expert"]
    levels --> index["index job"]
    index --> verify["verify_entry activity"]
    verify -->|"problems remain, attempts left"| index
    verify -->|"problems exhausted"| bad["fail: EntryNotVerified"]
    verify -->|clean| file{"root given?"}
    file -->|"yes"| filejob["file job writes listing<br/>root/topic.md"]
    file -->|"no"| out["return DistilledEntry"]
    filejob --> out
    out --> files["entry folder: index.md · summary.md<br/>beginner/intermediate/expert.md · wiki/ · source/"]
```

Only the index job repeats in the verify loop (problems feed its next
prompt; pages are not rewritten). Any child job failing for good stops the
workflow with its typed failure.
