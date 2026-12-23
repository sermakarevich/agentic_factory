# agentic_factory

Factory for headless coding agents on Temporal: durable `job`, `llm` and
`judge` steps, composed into workflows (distill, research, tutorial,
write_article, autocode, random_forest). Each coder harness — Claude Code,
OpenCode, Codex, agy (Antigravity) — runs on its own Temporal task queue with
its own worker and concurrency limit. Job records live in Postgres; workflow
history lives in the Temporal dev server.

Concepts and decisions: [docs/DESIGN.md](docs/DESIGN.md).
Codebase layout: [docs/CODEBASE.md](docs/CODEBASE.md).

## Prerequisites

- Python 3.13+ (pinned in `.python-version`) and [uv](https://docs.astral.sh/uv/) — the repo is one uv workspace.
- [`just`](https://github.com/casey/just) — every package has a justfile; the root one fans out.
- Docker — only for Postgres (`just db`, see `docker-compose.yml`).
- The `temporal` CLI — install with `just temporal-install`, or start the dev
  server with `just temporal` after installing it by hand.
- At least one coder CLI, installed and authenticated, for each provider you
  enable: `claude`, `opencode`, `codex`, `agy`. Workers run the CLI as the
  logged-in user, so its auth store must be reachable by the worker process.
- Optional, in `.env` (see `.env.example`): `OPENCODE_API_KEY` for plain llm
  calls, `TYPESAFE_API_KEY` for judge steps.

## Install

```bash
git clone https://github.com/sermakarevich/agentic_factory.git
cd agentic_factory
just sync              # uv sync --all-packages: one .venv for the whole workspace
cp .env.example .env   # fill in keys; set AF_STORE__URL (see Configuration)
```

The workspace installs two entry points into `.venv/bin`: `factory` and `af`
(the same CLI). Activate the venv or call them by path; the `just` recipes
below use them for you.

## Configuration

Settings ship in each package's `settings/settings.toml`. Per-machine changes
go in a sibling `settings.local.toml` (git-ignored), or as environment
variables `AF_<TABLE>__<KEY>` (dynaconf), e.g. `AF_JOB__PROVIDER=claude`.
Defaults worth knowing:

- **Store (Postgres).** `docker-compose.yml` publishes Postgres at
  `127.0.0.1:5433` (host 5432 often clashes with another local Postgres).
  Point the store at it in `.env`:
  `AF_STORE__URL=postgresql+asyncpg://factory:factory@127.0.0.1:5433/factory`
  — or change the compose port mapping to 5432 and keep the shipped default URL.
- **Providers = coder workers.** `runners/temporal_agentic_factory` ships
  `[providers.claude]` (2), `[providers.opencode]` (5) and `[providers.agy]`
  (2), each with `max_concurrent`. The CLI refuses a provider with no
  `[providers.<name>]` table, and only `factory coders` polls its queue.
  Enable Codex the same way in that package's `settings.local.toml`:
  `[providers.codex] max_concurrent = 1`.
- **Default models** live in `[harness.<name>] default_model` in
  `app/agentic_factory` settings (opencode: `opencode-go/muse-ember-1.1`,
  claude: `sonnet`, agy: `gemini-4-neon-high`, codex: the CLI's own default).
  A job's `--model` overrides them; agy only accepts its own model names.

## Run

```bash
just db                # Postgres (docker compose) + store migrations
just temporal          # Temporal dev server: 127.0.0.1:7233, UI on :8233
just runners 2         # main-queue workers (also (re)creates the cleaner schedule)
just coders            # one worker per [providers.<name>], on its coder queue
just temporal-health   # is the dev server up?
```

Once per Temporal server, register the job search attributes the UI shows
(run from `runners/temporal_agentic_factory/`): `just temporal-attributes`.

Prefer it at every login (macOS LaunchAgents `com.af.temporal` /
`com.af.runners`): `just autostart-install`, then `just autostart-status` /
`just autostart-uninstall`. Note it puts the coder CLIs' directories on the
launchd `PATH`.

First job — needs `just db`, `just temporal`, `just runners` and `just coders`
running:

```bash
just run "Create a file hello.txt containing the word HELLO" --provider opencode
# workflows: job, llm, distill, research, tutorial, write_article, autocode, random_forest
just run --help        # af run job options: --provider, --model, --workdir, --detach, ...
```

To run one coder job directly, with no Temporal in between:
`just job "prompt" --provider agy --model gemini-4-carbon-low` (from the root,
this delegates to `app/agentic_factory`'s `run_job.py`).

## Development

```bash
just sync    # install/sync every workspace member into .venv
just check   # ruff + format check + mypy + pytest for every package
just test    # tests only
just fmt     # format every package
```

Each package under `app/`, `runners/` and `common/` has its own justfile with
the same recipes scoped to that package.

## Layout and data

- `app/agentic_factory` — the job/step domain (harnesses under `job/coders/`: `claude/`, `opencode/`, `codex/`, `agy/`); other `app/*` packages are one application per workflow.
- `runners/temporal_agentic_factory` — Temporal binding and the `factory`/`af` CLI.
- `common/` — `factory_settings` (shared settings) and `factory_store` (Postgres schema/API).
- State: Temporal history in `~/.local/share/agentic_factory/temporal.db`;
  worker logs in `~/.local/share/agentic_factory/runner-logs/`;
  job outcomes and sessions in Postgres (`just db`).

## Workflow diagrams

One flowchart per workflow app, following the workflow code in
`runners/temporal_agentic_factory/.../workflows/<name>/`. Activities run on
the main queue (`agentic-factory`); coder jobs run as child `job` workflows
whose coder activity polls the provider's own queue
(`agentic-factory-coder-<provider>`). The `llm` and `judge` steps are
activities inside workflows, not workflows of their own. Two scheduled
single-tick workflows also run on the main queue and are not diagrammed:
`cleaner` (history trimming, twice a day) and `beads_poll` (disabled unless
started with `af beads start`).

### job — one coder run (the core every workflow composes)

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

### distill — one source into a knowledge-base entry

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

### research — a focus question into a folder of digests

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

### tutorial — a topic into numbered chapters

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

### write_article — a sketch into an article with materials

```mermaid
flowchart TD
    req["sketch (+ optional topic)<br/>materials_per_section"] --> topics["list_topics activity"]
    topics --> struct["structure job (structurer)<br/>structured sections by kind"]
    struct --> gate{"structure_problems clean?"}
    gate -->|"no"| bad["fail: BadStructure"]
    gate -->|"yes"| loc["locate_article activity<br/>make article folder + sketch.md"]
    loc --> res["research jobs × non-pointer sections — parallel<br/>failure leaves section with no materials"]
    res --> judge["judge step × every material — parallel<br/>relevance + authority<br/>failure counts as relevance 0"]
    judge --> keep["keep: relevance ≥ min_relevance<br/>capped per section kind"]
    keep --> dedup{"material already in KB?"}
    dedup -->|"yes"| linkkb["linked in place"]
    dedup -->|"no, web"| dist["child distill × materials<br/>semaphore 3 · failure = skipped"]
    linkkb --> links
    dist --> links["links job (linker)<br/>index.md of materials"]
    links --> write["write job (writer)"]
    write --> out["return ArticleOutcome<br/>article, words, notes, spend"]
```

Degradation is deliberate: a failed research job or judge degrades that
material/section (empty or relevance 0) instead of failing the run; only
the structure, links and write jobs are fatal.

### autocode — a feature spec into tested, committed code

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

### random_forest — one task asked many times, merged and counted

```mermaid
flowchart TD
    req["RandomForestRequest<br/>prompt, models, variations, executions"] --> open["open_folder activity<br/>fail BadFolder if folder holds a run"]
    open --> reword{"variations > 1?"}
    reword -->|"yes"| repl["rephraser llm step<br/>failure degrades to author's wording"]
    reword -->|"no"| trees
    repl --> trees["tree jobs × models×variations×executions — all parallel<br/>structured items · failures recorded, non-fatal"]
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
    rare -->|"yes"| check["checker job × one per model — parallel<br/>vote keep/drop on every rare item"]
    check --> decide["decide: kept if keeps > half asked<br/>dropped if drops > half, else disputed"]
    decide --> report["save_report activity<br/>result.json + report.md"]
    report --> out["return RandomForestOutcome<br/>decisions + spend"]
```

Answers are saved before anything downstream can fail, and single-tree
failures never fail the run — only zero answers or an unparseable merge do.

## Creating a new workflow

A workflow is three pieces: an **app** package (the domain: contract,
prompts, checks — plain Python, no Temporal), a **runner workflow** (the
ordering of steps on Temporal), and a **`af run <name>` CLI command**.
Imports point down only — `runners/ → app/ → common/`; an app never imports
Temporal or another app (shared code moves to `common/`). `random_forest`
and `distill` are the worked examples to copy.

### 1. The app package: `app/<name>/`

Skip this only if the workflow is pure plumbing over the existing
job/llm/judge steps. Otherwise copy a sibling app (e.g. `app/random_forest/`):

- `pyproject.toml` — package `<name-with-dashes>`, dependencies
  `factory-settings` + `pydantic` (add `agentic-factory` only if you need its
  job/step contracts), hatchling wheel with `packages = ["src/<name>"]`.
- `justfile` — copy a sibling's (`lint`, `fmt`, `typecheck`, `test`, `check`).
- `src/<name>/contract.py` — the request/result your workflow takes and
  returns, as plain pydantic models (data only; Temporal carries them).
- One module per responsibility for the domain logic (checks, counting,
  reports, ...), each a small named step. Flat `.md` prompt templates under
  `prompts/` behind one `prompt.py` if coder jobs are asked things.
- `src/<name>/settings/` — `settings.toml` + typed `model.py` + `load.py`.
  Every tunable (limits, timeouts, counts) lives here with a one-line
  comment; no hardcoded knobs in code.
- `tests/` mirror `src/`, folder for folder.
- Register the package: add `<name-with-dashes> = { workspace = true }` to
  `[tool.uv.sources]` in the root `pyproject.toml` (workspace members are
  the `app/*` glob, so no other edit), and add `app/<name>` to `packages`
  in the root `justfile` so root `just check` covers it.

### 2. The runner workflow: `workflows/<name>/`

In `runners/temporal_agentic_factory/src/temporal_agentic_factory/`:

- Add the app to `pyproject.toml` dependencies, then `just sync` at the root.
- `workflows/<name>/workflow.py` — the ordering. Imports that touch app
  code or settings go inside `with workflow.unsafe.imports_passed_through():`
  (the workflow sandbox). One small function per stage, so the run reads
  top-down even though each stage is one `await`:

  ```python
  @workflow.defn(name="summarize")          # the workflow type the cleaner/UI show
  class SummarizeWorkflow:
      @workflow.run
      async def run(self, request: SummarizeRequest) -> SummarizeOutcome:
          folder = await workflow.execute_activity(
              open_folder, request.folder,
              start_to_close_timeout=timedelta(seconds=30),
              retry_policy=RetryPolicy(maximum_attempts=3),
          )
          job = Job(provider=settings.summarize_workflow.provider,
                    model=settings.summarize_workflow.model,
                    prompt=prompt_for(request), workdir=str(folder))
          outcome = await run_job_with_report(job)   # child workflow, on the provider's coder queue
          return outcome_of(outcome, request)
  ```

- Compose existing steps instead of new infrastructure:
  - coder jobs as child workflows from `workflows/job/child.py` —
    `run_job_with_report(job)`, `run_job_with_structured_output(job, schema)`,
    `run_job_or_fail(job)` (jobs submitted with an output schema get the
    submission contract, reminders included);
  - one-shot model calls with `run_llm(LlmCall(...))` (`workflows/llm/workflow.py`);
  - judged answers with the judge step (`workflows/judge/workflow.py`);
  - fan out with `asyncio.gather` over child workflows/activities.
- `workflows/<name>/activities.py` — everything not allowed in the workflow
  sandbox: filesystem, the store, git, shell. Plain async functions; the
  workflow calls them with `workflow.execute_activity(...)` plus timeout and
  `RetryPolicy`. Progress lines for the Temporal UI: `log(...)` from
  `workflows/progress.py`. Share `workflows/failure.py` so a `JobFailed`
  becomes a typed, final `ApplicationError` instead of an endless retry.

### 3. Settings, cleaner, registration

- `settings/model.py`: add a `<Name>WorkflowSettings(Table)` (provider,
  model, timeouts, concurrency) — plus per-activity tables when an activity
  needs its own limits — and fields on the root `Settings`.
- `settings/settings.toml`: the matching `[<name>_workflow]` table, and a
  `[[cleaner.rules]]` entry (`workflow_type = "<name>"`, keeps + age) so
  history trimming covers the new type.
- `runner.py`: add the workflow class to `Worker(workflows=[...])` and every
  activity to `_activities(store)`.

### 4. The CLI command: `cli/<name>.py`

Copy `cli/distill.py`. The shape that matters:

- Build the request from options, passing only given options through
  `given({...})` (`cli/options.py`) so unset ones keep settings defaults;
  absolutize paths with `absolute(...)`.
- If the workflow runs coder jobs, refuse early with
  `refuse_unconfigured(settings.<name>_workflow.provider)` — it errors when
  the provider has no `[providers.<name>]` table, before anything starts.
- Start it with `new_id("<name>", slug, workflow_id)`, `connect()`, the
  configured `task_queue`, and job search attributes via
  `search_attributes.at_start(...)` when the run is job-shaped. Support
  `--detach`; otherwise wait and print the outcome as JSON (`awaited(...)`).
- Register in exactly one place, `cli/run.py`:
  `run_app.command(name="<name>", short_help="...")(<fn>)`.

### 5. Tests, docs, smoke run

- Runner tests mirror the layout: `tests/workflows/<name>/test_workflow.py`
  (Temporal test environment with fake activities — see
  `tests/workflows/random_forest/` and `tests/fakes.py`) and
  `tests/cli/test_<name>.py` (provider refusal, detach, ids). Tests never
  touch a real server (`tests/conftest.py` guards this).
- `just check` in the app package and in the runner package; after
  `pyproject.toml` changes, `just sync` at the root.
- Docs: layout entry in `docs/CODEBASE.md`, a section in `docs/DESIGN.md`,
  and a line in `docs/DECISIONS.md`.
- Restart the workers (`just runners-stop`, `just runners 2`; `just coders`
  too if providers changed), then smoke it small:
  `uv run af run <name> --help` and one tiny real run.

## Troubleshooting

- Jobs fail instantly with connection errors: Postgres is probably down — `just db`.
- Temporal unreachable: `just temporal-health` must print `SERVING`. Clients
  use `127.0.0.1:7233`, never `localhost` (on macOS that resolves to IPv6
  first and the dev server is IPv4-only).
- "provider … has no `[providers.<name>]` table": add the table (above), then
  restart `factory coders` — providers are read at worker startup.
- A submitted job sits queued: check the matching `agentic-factory-coder-<provider>`
  queue has a poller (`temporal task-queue describe --task-queue <queue>`)
  and read the coders log under `runner-logs/`.
