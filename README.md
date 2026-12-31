# agentic_factory

Factory for headless coding agents on Temporal: durable `job`, `llm` and
`judge` steps, composed into workflows (distill, research, tutorial,
write_article, autocode, random_forest). Each coder harness — Claude Code,
OpenCode, Codex, agy (Antigravity), pi — runs on its own Temporal task queue with
its own worker and concurrency limit. Job records live in Postgres; workflow
history lives in the Temporal dev server.

[![Agentic factory in four levels: the harnesses with their own commands, the shared abstractions they map onto, the steps of a job, and the workflow patterns built from jobs](docs/images/agentic_factory.png)](docs/images/agentic_factory.png)

Concepts and decisions: [docs/DESIGN.md](docs/DESIGN.md).
Codebase layout: [docs/CODEBASE.md](docs/CODEBASE.md).

## Prerequisites

- Python 3.13+ (pinned in `.python-version`) and [uv](https://docs.astral.sh/uv/) — the repo is one uv workspace.
- [`just`](https://github.com/casey/just) — every package has a justfile; the root one fans out.
- Docker — only for Postgres (`just db`, see `docker-compose.yml`).
- The `temporal` CLI — install with `just temporal-install`, or start the dev
  server with `just temporal` after installing it by hand.
- At least one coder CLI, installed and authenticated, for each provider you
  enable: `claude`, `opencode`, `codex`, `agy`, `pi`. Workers run the CLI as the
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
  `[providers.claude]` (2), `[providers.opencode]` (5), `[providers.agy]`
  (2) and `[providers.pi]` (2), each with `max_concurrent`. The CLI refuses a
  provider with no `[providers.<name>]` table, and only `factory coders` polls its queue.
  Enable Codex the same way in that package's `settings.local.toml`:
  `[providers.codex] max_concurrent = 1`.
- **Default models** live in `[harness.<name>] default_model` in
  `app/agentic_factory` settings (opencode: `opencode-go/muse-ember-1.1`,
  claude: `sonnet`, agy: `gemini-4-neon-high`, codex: the CLI's own default,
  pi: `opencode-go/muse-ember-1.1`).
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

- `app/agentic_factory` — the job/step domain (harnesses under `job/coders/`: `claude/`, `opencode/`, `codex/`, `agy/`, `pi/`); other `app/*` packages are one application per workflow.
- `runners/temporal_agentic_factory` — Temporal binding and the `factory`/`af` CLI.
- `common/` — `factory_settings` (shared settings) and `factory_store` (Postgres schema/API).
- State: Temporal history in `~/.local/share/agentic_factory/temporal.db`;
  worker logs in `~/.local/share/agentic_factory/runner-logs/`;
  job outcomes and sessions in Postgres (`just db`).

## Workflow apps

Every application under `app/` carries its own README with a flowchart of its workflow:

- [agentic_factory](app/agentic_factory/README.md) — the job core: one headless coder run, plus the llm and judge steps
- [distill](app/distill/README.md) — one source into a knowledge-base entry
- [research](app/research/README.md) — a focus question into a folder of digests
- [tutorial](app/tutorial/README.md) — a topic into numbered chapters
- [write_article](app/article/README.md) — a sketch into an article with researched, graded materials
- [autocode](app/autocode/README.md) — a feature spec into tested, committed code
- [random_forest](app/random_forest/README.md) — one task asked many times, merged and counted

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

## License

[Unlicense](UNLICENSE) — this software is released into the public
domain: anyone may copy, modify, publish, use, compile, sell, or
distribute it for any purpose, commercial or non-commercial, with no
conditions and no attribution required.
