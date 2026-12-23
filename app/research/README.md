# research app

A focus question into a folder of digests: discover candidate sources, rank them with the judge, distill the fresh ones, then topic digests, the five aggregate pages and one page per lens, led by an index and a `sources.md` ledger.

Workflow: `runners/temporal_agentic_factory/src/temporal_agentic_factory/workflows/research/` in the runner package; start it with `af run research ...` (see the root README).

```mermaid
flowchart TD
    req["ResearchRequest<br/>topics, focus, n_sources, lenses"] --> loc["locate_target activity<br/>make dated run folder"]
    loc --> disc["discover job (planning provider)<br/>candidates.json"]
    disc --> readc["read_candidates activity"]
    readc -->|"bad file"| bad["fail: BadTopic / BadCandidates"]
    readc --> rank["judge step × candidates — parallel<br/>shortlist / reserve / rejected"]
    rank --> assign["assign job (planning provider)<br/>sources + subtopics + lenses"]
    assign --> dist["child distill × fresh sources<br/>semaphore 3 · failure = skipped row"]
    dist --> dig["topic digest jobs × subtopics — parallel"]
    dig --> agg["aggregate jobs ×5 — parallel<br/>digest, overview, agreements,<br/>disagreements, open_questions"]
    agg --> lens["lens jobs × lenses — parallel"]
    lens --> ledger["write_ledger activity<br/>sources.md"]
    ledger --> idx["index job"]
    idx --> out["return ResearchedTopic<br/>run folder + index.md"]
```

Child distill failures are the only swallowed failures (ledger row
`skipped`); every other job's typed failure stops the run at that stage.
