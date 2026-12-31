# agentic_factory — codebase layout

Monorepo, one `uv` workspace. Three top-level folders with one
responsibility each. Concepts are defined in [DESIGN.md](DESIGN.md).

```
agentic_factory/
  pyproject.toml            # uv workspace root: lists members, shared dev tools
  justfile                  # delegates to each package's justfile (check, test, run, temporal, db)
  docker-compose.yml        # Postgres for the store: `just db`
  docs/
    DESIGN.md               # abstractions, needs, decisions
    DECISIONS.md            # decisions log: what was chosen, what was rejected, why
    CODEBASE.md             # this file
  app/
    agentic_factory/          # the application: everything that is not an engine
      pyproject.toml        # package `agentic_factory`
      justfile
      src/agentic_factory/    # event.py, failure.py, tokens.py, callback.py, logging_setup.py: what every layer shares
        job/                  # contract, callback, engine, session, continuation, ledger, usage, stats, context, outcome, record, defaults
          coders/             # harness base, catalog, decode, turn; claude/, opencode/, codex/, agy/ and pi/
          process/            # spawn, kill, environment, workdir, tail: the coder process
          report/             # contract (the report the coder submits), failure (the one code makes
                              # for a job the engine could not finish)
          submission/         # contract, schema (the one submission schema: report, output when
                              # asked), prompt (the submit request), check (jsonschema errors with
                              # paths), submit (save a valid submission, read it back), ask (the
                              # schema saved, the job asked), reminder
        step/
          judge/              # question, answer, contract, client, catalog, defaults, engine, typesafe: the judge step
          llm/                # contract, client, process, catalog, defaults, engine, claude, opencode: one prompt to a model, text or JSON back
        callbacks/            # log, json_lines, fanout, journal: the callbacks a run's start, events and end go to
        settings/             # settings.toml holds every default; model.py types it; load.py reads it
      scripts/              # run_job.py, run_judge.py: dev entry points behind `just`
      tests/
    distill/                # the application behind the distill workflow: one source into a knowledge-base entry
      pyproject.toml        # package `distill`; depends on factory_settings
      justfile
      src/distill/          # contract, sources (one module per kind), chunking, fetch, verify, topics
        prompts/              # one prompt API over flat .md templates
        settings/             # entry pdf limit, fetch limits and throttles, chunk bounds, verify minimum
      tests/                  # contract, fetch, prompts, settings, topics, verify, boilerplate, chunking, sources
    research/               # the application behind the research workflow: a focus question into a folder of digests
      pyproject.toml        # package `research`; depends on factory_settings
      justfile
      src/research/         # contract (request, candidate, plan, outcomes), run (the state and where a run lands), rank (judge questions, scores, order), ledger (sources.md by code)
        prompts/              # flat .md templates, one per job, and prompt.py: prompt() and values()
        settings/             # shortlist size, reserve share, lenses, candidate bounds, abstract limit
      tests/                  # contract, rank, run, prompts, ledger, settings
    tutorial/               # the application behind the tutorial workflow: a topic into numbered chapters
      pyproject.toml        # package `tutorial`; depends on factory_settings
      justfile
      src/tutorial/         # contract (request, plan, review, outcomes), plan (plan checks), review
                            # (the rewrite-or-not rule), run (the state, where a tutorial lands, the folder made)
        prompts/              # flat .md templates, one per job, house_style pasted into each (the KB
                              # rules file and notebook recipe named by vault path), and prompt.py
        settings/             # root, levels, formats, review rounds, rules, notebook recipe and examples
                              # (vault-relative), timeouts (notebook cell too), one table per role
      tests/                  # contract, plan, review, run, prompts, settings
    article/                # the application behind the write_article workflow: a sketch or topic into an article
      pyproject.toml        # package `article`; depends on factory_settings
      justfile
      src/article/          # contract (request, structure with sections of a kind: explain,
                            # research, pointer, the author's notes per section, notes to the
                            # author, materials, outcomes), structure (the structure checks),
                            # grade (judge questions, grade, the best kept per section by its
                            # kind), run (the state, where an article lands, the folder made,
                            # materials named once)
        prompts/              # flat .md templates, one per job (structure, research, links, write; the
                              # KB writing rules file named by vault path), and prompt.py
        settings/             # media folder, rules and example (vault-relative), candidate bounds,
                              # materials per section, relevance floor, one table per role
      tests/                  # contract, structure, grade, run, prompts, settings
    autocode/               # the application behind the autocode workflow: a feature spec into tested, committed code
      pyproject.toml        # package `autocode`; depends on factory_settings
      justfile
      src/autocode/         # contract (request, units, commands, findings, runs, result), order (build waves),
                            # run (the state, where a run's files land, its checks), written (files and test
                            # folders checked), old_tests (the test folders without the feature's), lock (test hashes), git (branch, commit), command (a repo command run)
        prompts/              # flat .md templates, one per job, rules pasted into each, and prompt.py
        settings/             # provider, models, timeouts, attempts, output tail
      tests/                  # contract, order, lock, run, prompts, written, settings
    random_forest/          # the application behind the random_forest workflow: a list-type task asked many
                            # times under varied wordings, merged and counted
      pyproject.toml        # package `random_forest`; depends on factory_settings
      justfile
      src/random_forest/    # contract, forest (the trees and the state the workflow grows), merge (check and
                            # repair the grouping), count (counts and the rare rule), decide (the votes), report
                            # (result.json and report.md), worker (each worker's record under workers/), folder
                            # (opens a run's output folder, refusing one that holds a run)
        prompts/            # flat .md templates, one per job, and prompt.py
        settings/           # [random_forest], rephraser, merger, tree, checker
      tests/                # contract, forest, merge, count, decide, worker, folder, report, prompts, settings
  runners/
    temporal_agentic_factory/ # Temporal binding: installs `agentic_factory`
      pyproject.toml        # package `temporal_agentic_factory`
      justfile
      src/temporal_agentic_factory/  # runner (the main-queue process), coders (the one process with a
                              # worker per provider's coder queue), other_coders (its single-instance
                              # check), client, identity, schedules (a Schedule's lifecycle: build,
                              # create or replace, delete, status): what several roles share
        workflows/            # every Temporal workflow with its activities; failure (JobFailed to
                              # ApplicationError, what their activities share)
          job/                # workflow, child (a job as a child workflow), coder_queue, session,
                              # execute, heartbeat, submission (ask_for_submission, read_submission),
                              # record, search_attributes (the ui's columns)
          judge/              # workflow (run_judgment), activity: the judge step for workflows that branch on an answer
          llm/                # workflow (run_llm), activity: the llm step for workflows that ask a model once
          distill/            # workflow, activities (fetch + verify), name (a source's url tail)
          research/           # activities (locate_target, read_candidates, write_ledger), workflow
                              # (the chain of jobs and child distill runs)
          tutorial/           # activities (locate_tutorial), workflow (designer, chapters at
                              # once with review rounds, finish)
          article/            # activities (locate_article, read_materials), workflow (structure,
                              # research per section, judge, child distill runs, links, write)
          autocode/           # activities (branch, commit, check, file checks, old tests, test hashes), workflow
                              # (requirements to gate; code runs git, tests and the test lock)
          random_forest/      # activities (open_folder, save_worker, save_answers, save_report), workflow (rephrase, trees at once,
                              # merge and count, check per model)
        watchers/             # things that watch a state and start workflows
          beads/              # client (bd calls on the database af owns), home ([beads].home),
                              # models, shell (`bd` subprocess, captured or forwarded), markers (the
                              # `[af] ...` comments), front_matter (the description's `---` block),
                              # parameters (the af_job fields), mapping (bead to job), ending (close
                              # or block a finished bead), poll, temporal, tick (the tick activity),
                              # workflow (beads_poll: one tick), control (the beads-poll schedule:
                              # start, status, the old watcher ended)
        cleaner/              # rules (the summary models and which runs one rule deletes, pure),
                              # clean (the clean_history activity: list, select, delete), workflow
                              # (cleaner: one clean), schedule (the cleaner schedule: start, status)
        cli/                  # app (the `af` typer app), run (the `af run` group: the one list of
                              # workflows), one module per subject (job, distill, research,
                              # tutorial, article, autocode, random_forest: `af run <workflow>`; coders; llm: one model call run
                              # here, no Temporal), errors, ids (readable
                              # workflow ids), options, providers (refuses a provider with no settings table), workflows
                              # (status, result, list, cancel, terminate, health)
          beads/              # app (the `af beads` group), opened (the configured database),
                              # job_options (the `af run job` options add and set share), submit
                              # (add, set, retry), database (init, list, show, close), poller
                              # (ready, poll --once), watcher (start, stop, restart, status of the schedule),
                              # forward (`bd ...` and unknown commands passed to bd)
          cleaner.py          # the `af cleaner` group: start, stop, restart, status, run
          output.py           # the `af output` group a coder runs: submit, schema, show
        settings/             # server address, activity limits, [providers.<name>] coder limits, one table per workflow
                              # and activity ([job_activity], [distill_workflow],
                              # [research_workflow], [locate_activity], [candidates_activity],
                              # [tutorial_locate_activity], [article_workflow],
                              # [article_locate_activity], [article_materials_activity],
                              # [autocode_activity], [random_forest_activity], [job_workflow],
                              # [submission_activity], ...)
      tests/                  # mirrors src: workflows/<subject>/, watchers/beads/, cleaner/, cli/;
                              # fakes.py and workers.py (a main worker plus one per coder queue),
                              # fake_bd.py (a scripted `bd`) and fake_schedules.py (schedules and
                              # runs in memory) at the top
    argo_agentic_factory/     # NOT built. README only, see "Why runners/"
  common/
    factory_settings/       # the settings loader (dynaconf + pydantic) and the values every package shares
      pyproject.toml        # package `factory_settings`
      justfile
      src/factory_settings/ # table.py (Table base), load.py (load), vault.py (knowledge-base folders, a root chosen per run), shared.py + settings.toml ([store] url, [vault] folders)
      tests/
    factory_store/          # the database: schema.py (tables, output_schema among them), store.py (async API), clean.py, migrations/ (alembic)
      pyproject.toml        # package `factory_store`
      justfile              # check, migrate, revision
      src/factory_store/
      tests/                # on in-memory sqlite; test_migrations runs alembic on a temporary file
```

## Responsibilities

**app/** holds the applications, one folder each. An app is one domain
as plain Python: it knows nothing about Temporal and imports no other
app. What two apps would share moves to `common/`.

**app/agentic_factory** owns the job and step domain. It holds the
atomic abstractions:

- **step**: one call to a model that is not a coder: the llm step (one prompt, text or JSON back) and the judge step.
- **job**: one headless coder run (`Job`, `JobResult`, `Event`, failures,
  the harness per coder, the engine that runs one, the session made before
  the first try, continuation for retries, stats, the one submission the
  coder hands back with `af output submit`: its report, and its output
  when a workflow asked for one).
- **callbacks**: the callbacks a run's start, events and end go to (log,
  fanout, the journal that records the try in the store).

Every function here is callable from a test or a script with no engine
running. A new step or job feature is added here and only here.

**app/distill** owns the distill domain: how a source is fetched (one
module per kind behind one `fetch`) and cut into chunks, what each job
is asked (one prompt API over flat `.md` templates, filled by a two-line
`string.Template` renderer in the prompts module), how a finished
entry is checked. The vault's folders live in `common/factory_settings`
(`vault.py`), shared with the research app. It holds no Temporal
and no `agentic_factory` import; the runner's distill workflow orders
its steps.

**app/research** owns the research domain: how a focus question becomes
a folder of digests (the request, the candidates, the judge ranking, the
plan, what each job is asked (`prompts/`), where a run lands). It holds
no Temporal and no `agentic_factory` import; the runner's research
workflow will order its steps. What it shares with distill lives down a
layer: the vault's folders in `common/factory_settings`.

**app/tutorial** owns the tutorial domain: how a topic becomes numbered
chapters under `<root>/<name>/` (`--root`, default `knowledge/tutorials`) (the request, the designer's
plan and its checks, the review rule, what each job is asked, where a
tutorial lands). It holds no Temporal and no import from another app; the
runner's tutorial workflow orders its jobs.

**app/article** owns the article domain: how a sketch or a topic becomes a
researched article under `<media>/<date>-<name>/` (`--media`, default
`knowledge/media`) (the request, the structure and its checks, the judge's
questions and which materials are kept, what each job is asked, where an
article lands). It holds no Temporal and no import from another app; the
runner's write_article workflow orders its jobs and child distill runs.

**app/autocode** owns the autocode domain: how a feature spec becomes
tested code on `autocode/<feature>` (the request, the units and their build
order, where the docs and tests land, what each job is asked, the test
lock, and the git and command calls the workflow's activities make). It
holds no Temporal and no import from another app; the runner's autocode
workflow orders its jobs and checks.

**app/random_forest** owns the random_forest domain: how a list-type task
becomes a merged, counted list of items, with rare items checked by votes
(the request, wordings, findings, merged items, the counts and rare rule,
the votes, the reports, what each job is asked, where the output lands). It
holds no Temporal and no import from another app; the runner's random_forest
workflow orders its steps and trees.

**runners/temporal_agentic_factory** owns the engine binding and the
workflows. It wraps app functions as Temporal activities, implements the
workflows that compose them (the job workflow, the job with structured
output, distill, research, tutorial, write_article, autocode, random_forest) and exposes the CLI (`runner`, `coders`, `run job|research|distill|tutorial|write_article|autocode|random_forest`,
`beads`, `cleaner`, `attributes`). It is grouped by role, then by subject
inside each role: `workflows/` holds one folder per workflow with its
activities, `watchers/` the things that watch a state and start
workflows (the beads poll schedule), `cleaner/` the schedule that deletes old
runs, `cli/` the `af` command with one module per subject, and
`settings/` the runner's settings. A module used by one subject sits in that
subject's folder, one used by one role at that role's root
(`workflows/failure.py`), one used by several roles at the package root
(`client.py`, `coders.py`, `schedules.py`). The cli imports workflows and watchers, the
watchers import workflows, workflows import neither. Workflows are implemented
here because their code is written against the engine API, and every artifact
a workflow needs (its activities, its settings table, its cli command) lives
in this package. It contains no domain logic: if a function does not mention
Temporal, it belongs in `app/`.

**runners/argo_agentic_factory** is a placeholder with a README only. It
exists to make the split honest: if the engine ever changes (Argo
Workflows on Kubernetes, Prefect, plain cron), only a new folder under
`runners/` is written and `app/` is untouched. It is not on the roadmap.

**common/** holds libraries that two or more apps need, one named
package per folder. Today: `factory_store`, the database (schema,
migrations, async API) that both the app's callbacks and the runner's
activities write through; `factory_settings`, the settings loader and
the values every package shares. A module moves here only when a second app needs it,
never speculatively. `common/` is a folder of packages, not a Python
module named `common`; the rule against `common.py` files still holds
inside every package.

## Dependency direction

```
runners/*  →  app/*  →  common/*
```

Imports point down only. `app/` never imports a runner. `common/`
never imports an app. Two packages in the same layer do not import
each other (`distill` does not import `agentic_factory`); what they
share moves down a layer.

## Structure rules

From the knowledge-base recipe `coding/clean_code/python`, applied to every
package here:

- Favor simplicity, readability, evolvability and maintainability over
  cleverness. Avoid complexity.
- Organize code top-down for progressive disclosure: lower-level code
  lives in folders below the code that calls it.
- Calls and imports point down only. No cycles, no upward imports.
- A module used by two or more siblings moves up to their nearest
  common ancestor.
- Cross-cutting modules stay at the package root. Shared code is never
  nested under one caller.
- One file, one job. Small files. Add a sibling file instead of a
  second responsibility.
- Files are grouped by what they are about, one folder per group, as
  soon as a folder holds more than a dozen files or a group of siblings
  share a prefix (`summary_*.py` is a `summary/` folder). The folder's
  `__init__.py` docstring names the group; the modules keep their plain
  names inside it (`summary/parse.py`, not `summary/summary_parse.py`).
- Name files by behavior in one or two plain words. Never `utils.py`,
  `helpers.py` or `common.py`.
- Directories are namespaces only. Code lives in a named module inside
  each directory.
- Every `__init__.py` is empty of code, so each object has exactly one
  import path. Its only content is a docstring saying what layer this
  folder is and what lives below it.
- One function, one level of abstraction. A function is either a
  sequence of named steps (each a call, read top to bottom as a story) or
  the detail of one step. Filling a default, making a directory and
  parsing a stream do not sit in the same body; each becomes a named
  step whose body is the only place that knows how. Long branches of a
  dispatch become one function per branch behind a table.
- Each step is isolated. It gets what it needs as arguments, returns what
  it made, and touches nothing the other steps use. A step never reaches
  into the caller's locals or leaves work half done for the next step.
- Names say what a function does or returns in plain words, so the
  sequence of steps reads without opening any of them:
  `_with_default_model`, `_read_line_within_limits`, `_job_as_report_request`.
  Never a vague verb: `_prepare`, `_process`, `_handle`, `_drive`,
  `_setup`, `_do`, `_run` (for anything but the engine's entry point).
- One way to get a dependency. A function takes the harness, client or
  store it needs as a required argument; the caller picks it
  (`harness_for`, `client_for`). Never `x = x or make_x()`: an optional
  argument with a fallback is two code paths, one of them untested.
- No hardcoded knobs. A value that tunes behaviour (a size, width,
  limit, timeout, delay, default) lives in the package's
  `settings/settings.toml` with a typed field in `settings/model.py` and
  a one-line comment saying what it does. Never a module constant, never
  an inline literal. Facts of a protocol or contract (an env var name, a
  header, a JSON key, a regexp, a prompt) stay in code as named
  constants beside their one user, grouped in an enum when there are
  several of a kind.

How to apply when reviewing or refactoring:

1. Map the target top-down: entry points first, then what they call.
2. Flag every violation with file path, rule broken and the concrete
   move.
3. Fix one violation per change, review-sized, tests after each move.
4. Do not add abstractions, comments or docstrings to explain bad
   structure. Move the code instead.

## Tooling

- `uv` workspace: the root `pyproject.toml` lists members under
  `[tool.uv.workspace]`; each package declares its own dependencies.
  `runners/temporal_agentic_factory` depends on `agentic_factory` and
  `distill` as workspace members.
- `just check` at the root runs every package's `check` (ruff, mypy,
  pytest). Each package's `justfile` is self-contained so a package can
  be checked alone.
- Tests mirror `src/` folder for folder inside each package.
- `just db` starts Postgres (docker compose) and applies the store's
  migrations; `just db-migrate` applies them alone. A schema change is
  `just revision "<what changed>"` in `common/factory_store`, then a
  review of the generated file under `migrations/versions/`.
