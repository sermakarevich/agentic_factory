# agentic_factory — design

Temporal-based orchestration for AI-agent work. Successor to `fleet`.
Temporal owns state, retries, schedules and history. We own the runner
that drives coder CLIs, the abstractions below, and the artifacts.

## Atomic abstractions

| # | Name | Meaning | Temporal shape |
|---|------|---------|----------------|
| 0 | **step** | one request to a model outside a coder: the **llm step** sends one prompt (no tools, no session) and gets text or a JSON object back over the coder CLIs' subscriptions; the **judge step** asks typed questions over a state and gets probabilities back (needs an API key) | short activity |
| 1 | **job** | one headless harness run (`claude -p`, `codex`, `opencode`, `agy`, `pi`); cheap tokens via subscription | long activity with heartbeats |
| 2 | **workflow** | jobs and steps composed: a job, a step that shapes its output, another job; Python around them (worktree, bead status); static or dynamic fan-out | workflow made of activities |
| 4 | **watcher** | monitors a state (beads, X) and starts workflows | long-running workflow with a timer loop; deterministic run ids |
| 5 | **schedule** | starts a workflow on cron | Temporal Schedule |
| 6 | **manual trigger** | starts a workflow from the CLI | CLI over the Temporal client |
| 7 | **hil** | human in the loop: escalate and ask (`ask_human ask` CLI) | blocking CLI call + stderr heartbeats inside a job; signal at workflow level |
| 8 | **artifacts** | deliverables plus a report explaining the work | activity return value + artifact store |

Vocabulary rules:
- The process that polls Temporal task queues is the **runner**, never
  "worker". "Worker" is not a concept here any more (decision Sep 2026, below).
- **run** = one execution of a workflow. **try** = one attempt of an
  activity. The word "task" is avoided (a beads task and a Temporal task
  differ).

## Use case

Execute any AI-agentic run: coding, automation, data collection,
document processing, communication. Started manually, by a bead, by a
watcher, or by a schedule.

## Needs and how they are met

1. **Worker crash → continuation.** Every try of a job runs in one
   session, made by an activity before the first try. The job activity
   gets its attempt number from Temporal and the session's last context
   size from the last heartbeat. The prompt opens with a continuation
   header. Completed setup activities are not redone.
2. **Workflow crash → skip finished steps.** Native: completed
   activities and child workflows replay from history. The broken step
   retries as in (1).
3. **Hangs with cause-aware restart.** The runner parses the harness
   stream and raises one typed error per cause:
   - `RateLimited(resets_at)` → sleep until reset, retry
   - `ContextPressure` → kill at token threshold, retry with the report
   - `ProviderError` / `NetworkError` → backoff retry
   - `Stalled` (no output for N min) → kill, retry
   - `Blocked` (coder asked for a human) → non-retryable, wait for signal
   - unknown → bounded generic retry, then escalate via hil
4. **Observability.** Every event of every try is a row in the store
   (Postgres), and the coder submits a report with a verdict at the end of
   the job (`af output submit`). Temporal UI shows graph, timing, retries. Langfuse (fed by the
   same stream) is planned for turns, tool calls and tokens.

## llm job contract

Lives in `agentic_factory/tokens.py`, `event.py`, `failure.py` (shared with calls) and `job/` (contract, coders, and the loop that runs one). Engine-agnostic.

- `Job` — what to run: provider (the harness: claude, opencode, codex, agy, pi), model, `name` (what the job is
  for, in a word or two; labels its activities in the UI and its failure), prompt, workdir, tools,
  timeout_sec, stall_sec, context_limit_tokens, `session_id` (session of an earlier try)
  and `session_tokens` (its last known context size).
  Built by a job definition, sent to the activity.
- `JobResult` — what the run produced: session_id, tokens, cost_usd, usage_known,
  duration_sec, plus `stats` (turns, tool_calls, tool_failures). Built by
  the engine from the `finished` event, the ledger it kept over the stream
  and its own clock. Whether the work is done is not decided here: the
  stats are evidence, and the coder says what it did in the report it
  submits (see "How a job hands back its result").
- `Tokens` — input, output, cache_read, cache_write. Per turn in events,
  total in the result.
- `Event` — one normalized message of the coder's stream, named after
  LangChain messages: kind (session, ai, tool, rate_limit, finished,
  compaction, unknown), at,
  session_id, content, tool_calls (id, name, args), tool_call_id, name, error
  (on tool: the call failed), usage
  (tokens of the turn, totals on finished), cost_usd, resets_at, raw (the
  original line). One `ai` event per model turn, then one `tool` event per
  tool output. A line the harness has no rule for becomes `unknown` with
  the text as content, so a changed stream can be debugged from the log.
  A run that ends without `finished` means the coder died.
- `Harness` (`job/coders/harness.py`) — abstract base, one subclass per coder, one instance per run: `command(job)` builds
  the command line, `parse_line(text)` turns one stdout line into events and
  raises a failure when the coder cannot continue, `end_of_stream()` is called once
  stdout closes and returns whatever the stream left unsaid (default
  nothing), `compact_command(session_id, model)` asks the coder to summarize the
  session, `environment()` names variables the coder needs on top of ours, and `compacts_while_running` says whether that may happen beside a
  live run. `new_session_command(workdir)` creates an empty session and
  `parse_session(stdout)` reads its id; an empty command means the coder
  takes an id we choose. All sync: pure translation, no process is started
  here. The engine and callbacks are async. Each harness names its `default_model`.
- `Callback` (`callback.py`) — a base with one no-op method, `on_event(event)`,
  shared by steps and jobs. `JobCallback` (`job/callback.py`) adds the job's
  lifecycle: `on_start(job)` once the session is known and before the coder
  starts, `on_end(JobEnd)` once, on a result, a `JobFailed` and a
  cancellation alike, and `on_line()` for every line the coder writes, also
  one that makes no event yet. `JobEnd` carries the result or the failure text
  (`Kind: message`, or `cancelled`) and what the ledger counted so far:
  tokens, cost, duration, stats. The runner fans out to a heartbeat, a log
  and a journal callback; the engine does not know who listens.
- Failures — `JobFailed` subclasses, one per retry rule: `RateLimited
  (resets_at)`, `ContextPressure`, `Stalled`, `TimedOut`, `ProviderError`,
  `NetworkError`, `CoderCrashed(exit_code, stderr)`. Raised only when no
  result exists.
- `run(job, callback, harness) -> JobResult` in `job/engine.py` — the single entry point.
  The prompt goes to the coder as it is; the workflow has already added
  the submit request to it.
  Takes the harness the caller picked (`job/coders/catalog.py`), fills the default model, starts the
  process in workdir (both as cwd and as `PWD` in the environment), feeds
  every event to the callback, kills the process on stall, timeout,
  context over limit, a harness failure or cancellation. Exit without a
  `finished` event or with a non-zero code is `CoderCrashed`.
  A kill is a request first (SIGTERM, `job.stop_wait_sec` to comply), then
  SIGKILL to the process group: agy starts shell commands in a group of
  their own, which only agy itself can stop.

Coder quirks learned from smoke runs (opencode v2.0.12):
- `opencode run` needs `--standalone`, else the last `step_finish` line
  never arrives. Even with it the final line is nearly always lost (7 of
  7 runs on Sep 30, with stdout a file too): the run client exits on the
  session going idle before it has drained the last `step-finish` part
  (upstream issues #26855, #31435, #31365). So the harness finishes the
  run in `end_of_stream()`, and `finished` then has no usage. The engine
  reads the try's usage back from opencode's own record of the session
  (`job/usage.py`: `opencode api --standalone session.message.list`, the
  assistant messages created since the try began, summed; reasoning
  tokens left out as the stream leaves them out). When that read-back
  fails too, the result keeps the sum of the turns the stream carried
  (zero for a one-turn answer) and `JobResult.usage_known` is false: a 0
  there is "not known", never "free". Seen live on Sep 30 (`job-ef580a12`).
- opencode takes its working directory from `$PWD`, not from the real
  cwd. The engine sets both.
- The first standalone start can take ~45 s (plugins and MCP servers
  connect). `stall_sec` must stay above that.
- There is no tool allow-list flag, so `Job.tools` is not enforced there.
- Resume works: `--session <id>` continues the earlier session and the
  `finished` event carries the same session id.

Coder quirks learned from smoke runs (claude 2.1.x):
- `--allowedTools` is variadic and swallows what follows, so the prompt
  goes right after `-p`.
- claude waits on an open stdin, so the engine starts every coder with
  stdin closed.
- Without a tool list the run uses `--dangerously-skip-permissions`, as a
  headless run has nobody to answer a prompt. With a list only those tools
  are allowed and the rest is denied.
- `rate_limit_event` is emitted on every run once usage passes a warning
  threshold; only status `rejected` is a failure.
- `result` carries the totals and `total_cost_usd` computed by claude, so
  nothing is summed in the harness; a stream without `result` is a crash.

### Codex

`codex app-server` speaks JSON-RPC over stdio. A subprocess adapter
creates a persistent thread and adds an initialization item before the
first try. Each try resumes that thread by ID. The harness translates
stream notifications into job events and counts model request usage
within that try. A compaction request waits for its turn to complete.

Workflow jobs use a session-bound `factory.submit` MCP tool to send their
report and structured output to the same validator used by
`af output submit`. The shell runs with the workspace-write sandbox,
whose policy (`_sandbox_policy()` in the bridge) also carries
`writableRoots` with the ask_human store directory (`ASK_HUMAN_DB`'s
parent, else `ASK_HUMAN_HOME`, else `~/.ask_human`): executing an
external CLI needs no root, but writing its store outside the workspace
does, so `ask_human ask` works from the sandboxed shell too (verified
live with a Codex job asking via Telegram). Trade-off: the shell can
also write that directory directly.
Codex jobs reject an explicit `--tools` list.

To enable Codex, install and authenticate Codex for the worker account.
The adapter was developed against Codex CLI 0.174.0. Add this to the
Temporal runner's `settings.local.toml`, or set
`AF_PROVIDERS='@merge {codex={max_concurrent=1}}'` for the CLI and workers.

```toml
[providers.codex]
max_concurrent = 1
```

For the pilot, run all main-queue runners and the Codex worker on one host
under the same Codex configuration and state directory. Restart both
worker roles after enabling the provider. Then run
`af run job "Describe the repository" --provider codex` from the target
workdir. Pass `--model` to select a model, or set
`AF_HARNESS__CODEX__DEFAULT_MODEL` for a factory-wide choice. With neither,
Codex uses its configured model.

### agy

`agy` (Antigravity CLI) runs Google's Gemini models on the owner's
subscription; the default is `gemini-4-neon-high`. Measured on 1.6.2:

- Every run gets `--no-server`. By default agy hands the work to one shared
  background server, which also serves the owner's own windows and does not
  have the job's environment (the submit command needs it).
- agy names its conversations itself. Started with a closed input it opens
  one, prints its id and exits in about 3 s without calling a model; that is
  `new_session_command`. Tries then use `--conversation <id>`.
- `result.usage` counts the whole conversation, earlier tries too, so the
  harness sums the steps of its own run. A helper agent's tokens are not in
  the stream and so not in the totals. No cost is reported.
- Without `--model` a resumed conversation uses the default model of the
  owner's settings, which can be another company's with its own quota. So
  `compact_command` takes the job's model.
- A model turn is reported before its tool calls, so the harness holds the
  turn back until its calls have ended. A long shell command goes to the
  background: the turn goes on and the command's result comes later.
- There is no tool allow-list flag: a job with `--tools` is refused, as for
  Codex.
- The shell is sandboxed by default, in print mode too, sandbox-exec style:
  it refuses CLIs such as `ai` and `af` (`zsh:1: operation not permitted: ai`)
  and writes outside the workdir. Print mode's `run_command` has no
  `BypassSandbox` argument (the terminal UI's per-command bypass), so the
  sandbox is lifted only by the run's flags: `--dangerously-skip-permissions`
  and `--mode auto`, both named in `command` and `compact_command`. Neither
  the permissions allow-list nor `enableTerminalSandbox` in settings lifts
  it in print mode (measured Dec 28, 2026). In the owner's interactive
  sessions the same block shows until the model retries a command with
  `BypassSandbox: true` and the owner approves it.
- A quota error becomes `RateLimited` when it says when the limit lifts,
  else `ProviderError`. No real one has been seen yet; the wording is taken
  from other versions.

### pi

`pi` (pi coding agent) runs any of its providers' models on the owner's own
pi auth (`~/.pi/agent`); the default is `opencode-go/muse-ember-1.1`, named
`provider/id` as pi's `--model` takes it. Measured on pi 1.12.0:

- `-p --mode json` prints one JSON object per line: a `session` header, then
  `message_end` per finished message. An assistant message is one `ai`
  event (text blocks, `toolCall` blocks, usage with cost per turn), a
  `toolResult` message one `tool` event — `tool_execution_*` repeats the
  same outcomes, so it is ignored rather than counted twice.
- `agent_end` does not finish a run: pi may auto-retry or compact-and-retry
  after it. `agent_settled` does, and carries `finished` with the totals
  summed over the run's turns. A run that ends without it is a crash.
- pi retries a failed turn itself three times and still exits 0, so the
  harness raises on the turn: `error`/`aborted` stop reasons become
  `ProviderError`, `length` becomes `ContextPressure`. A bad model then
  fails in seconds, not after pi's own retries.
- `--session-id <id>` creates the session with our id or resumes it, as for
  claude: no session is made ahead. The prompt goes last, after `--`, so a
  prompt starting with `-` or `/` is a task, never an option or a command.
- `/compact` as a `-p` prompt compacts nothing: pi sends it to the model as
  plain text. Compaction before a resume is the RPC bridge
  (`job/coders/pi/bridge.py`, as Codex's): one `compact` command over
  `pi --mode rpc` in the workdir. Mid-run pi compacts by itself near the
  model's own limit; its `compaction_end` becomes a `compaction` event and
  the summary's usage joins the totals.
- `--tools` is a real allow-list of tool names (pi's own: `read`, `bash`,
  `edit`, `write`, ...), so a job's list is enforced. It cannot allow only
  the submit command — pi names tools, not commands — so `bash` is added to
  a restricted list whole (`tools_with_command`), where claude allows
  `Bash(<af> output submit:*)`.

## Continuation

The session is chosen before the first try, so every try starts the coder
the same way: `--session <id>` (opencode), the session flags of claude,
`thread/resume` (Codex) or `--conversation <id>` (agy).
Nothing on our side decides between "resume" and "start over"; the coder's
session holds whatever the earlier try did, possibly nothing.

`job/usage.py`: `recover_usage(harness, job, since)` is the read-back
above, for any coder whose `usage_command` is not empty. Best effort and
bounded by `job.usage_wait_sec`: a failure, a timeout or an answer that
is not the record leaves the usage unknown; the result does not depend
on it. It runs only for a run that reached a result; a crashed or killed
try reports the sum it saw. What it finds becomes a `usage` event, sent
to the callback after `finished` and added to the ledger like any other
event, so the journal and the transcript carry the totals too: the
transcript reads `finished: no usage` and then `usage read back from
the coder: in=... out=...`.

`job/session.py`: `create_session(job)` makes that session. For a coder that
takes any id we choose (claude: `new_session_command` is empty) it is a
uuid. For opencode it runs `opencode api --standalone session.create` in
the workdir and reads the id from the answer (sessions are scoped by
project, so the workdir matters; errors come back as JSON with exit 0, so
the answer is validated). The job engine calls it when a job arrives without
a session, for direct runs; a workflow calls it as an activity before try 1,
so that retries share the result.

`job/continuation.py`: `continue_job(job, attempt, session_tokens)` is the
job for try N: the same job and session, the session's last known context
size (so the engine knows whether to compact first), and a header saying
it is a continuation. Try 1 is unchanged. Kept as its own module because
the header is prompt wording the coder sees: app, not runner.

What a retry sends was a choice. The bare prompt again, with nothing about
the retry, was tried on claude: it redid the first step of a killed job and
only afterwards mentioned the earlier attempt. "Continue where you left
off" instead of the prompt reads best to the coder, but needs a probe of
whether the session has any message (a try can die before the coder wrote
one; "continue" in an empty session ends as a false success). claude's
probe is the transcript file the flag choice already uses; opencode's would
be an API call per retry. Chosen: header plus prompt. It needs no probe,
every try on every coder sends the same form, and the header says why the
task appears twice. Whether coders then reliably skip finished work is not
proven: the kill tests' prompt itself said to skip.

Per coder, checked live:

- claude has no single flag: `--session-id <uuid>` starts a session and
  fails with "already in use" on a second run; `--resume <id>` continues one
  and fails with "No conversation found" on a new id; both together are
  refused. The harness picks the flag by whether claude has a transcript
  for the id (`job/coders/claude/store.py`: `<config dir>/projects/*/<id>.jsonl`,
  honouring `CLAUDE_CONFIG_DIR`). A try that died before claude wrote the
  transcript starts the session again, which is right.
- opencode `--session` must name an existing session (`Session not found`
  otherwise, v2.0.12). `session.create` through its API CLI makes one and
  `--session` on it runs and later resumes it with history. Tried and
  rejected: inserting a row with our id into the `session_v2` table of
  `~/.local/share/opencode/opencode.db` also works but writes into a
  private, versioned store whose rows must match the project.
- pi `--session-id <id>` opens the current directory's session with that id
  or creates it (a warning on stderr, exit 0), so the id is ours as for
  claude and no session is made ahead. Sessions are scoped by directory,
  so a resume must run in the job's workdir, which every try does.

Decision Sep 2026: there is no "worker" in the app. A first cut had a
`worker/` package (definitions with before and after step lists, a state
threaded through Python steps, an in-process chain) mirrored by a Temporal
workflow. It was dropped: the chain was written twice, nothing but a test
called the app's copy, and the Python steps competed with the llm step for
the name. What surrounds a job (workdir, worktree, bead status, tests,
verdict) is written as Temporal workflows composing the two activities, and
any Python that such a workflow needs lives in the app as plain functions
called from an activity.

## Temporal binding

`runners/temporal_agentic_factory`. Activities are one-line wrappers around
the two engines; workflows compose them; retries never appear in workflow code.
The package is grouped by role, then by subject: `workflows/` (one folder per
workflow with its activities), `watchers/` (the beads poll), `cli/` (the `af`
command, one module per subject) and `settings/`; the root holds what several
roles share (`runner.py`, `coders.py`, `other_coders.py`, `client.py`, `identity.py`).

- `create_session(job)` — the app's `create_session`, once per job before
  the first try; Temporal keeps the id in history, so a retry of the job
  activity never makes another.
- `execute_job(job)` — reads its attempt number and the previous try's last
  heartbeat (context size) from `activity.info()`, applies `continue_job`,
  runs the job engine with the heartbeat, log and journal callbacks, and
  maps each `JobFailed` to an `ApplicationError` typed by the class name.
  It is the one activity on its provider's coder queue,
  `<[temporal] task_queue>-coder-<provider>` (`workflows/job/coder_queue.py`),
  with no schedule-to-start timeout: waiting there for a free coder slot
  never fails a job. Every other activity stays on the main queue.
  The try's row is the journal callback's: opened on `on_start`, closed
  on `on_end` with the outcome, failure, totals and result.
  `RateLimited` sets `next_retry_delay` to the reset time. Heartbeat details
  are our `Heartbeat` model: time of the last event, event count, context
  size of the last model turn.
- `ask_for_submission(request)` and `read_submission(session_id)`
  (`workflows/job/submission.py`) — around every job: the first builds the
  submission schema (the report, and the output when the request carries
  an output schema), saves it under the job's session and returns the job
  with the submit request in its prompt and `af output submit` allowed in
  its tools, naming `af` by its absolute path (the one beside the
  runner's Python), because a coder's PATH need not hold it; the second
  returns what the coder last submitted (`Submitted`: report, output), or
  None. One store call each, behind the `submission_activity` timeout and
  retries.
- `fetch_source(request)` and `verify_entry(research_dir)` — the
  `distill` app's fetch and check, each on a thread, behind the
  `fetch_activity` and `verify_activity` timeouts and retries. Free
  functions: neither needs the store.
- Activities are methods of small classes (`SessionActivity`,
  `JobActivity`, `SubmissionActivity`, `RecordActivity`) that take the store in
  their constructor: `runner.py` makes one `Store` per process, gives it to
  each and disposes it when polling ends. A `JobFailed` whose `retryable`
  is false (`CoderNotFound`, `SessionNotCreated`) becomes a non-retryable
  `ApplicationError`, so Temporal stops the tries at once.
- `record_job(outcome)` — at the job's end: the app's `job/record.py`
  reads the session's tries, sums them and writes the `job` row. One store
  write behind the `record_activity` timeout and retries; a write that
  failed for good is logged, the workflow still returns the outcome.
- `JobWorkflow` (`workflows/job/workflow.py`, type name `job`) — one job,
  given as a `JobRequest`: the job and, optionally, the JSON schema of a
  structured output it must hand back. Returns a `JobOutcome`. Its body,
  `run_job_here(job, output_schema)`, makes the session first when the job
  has none, asks for the submission, runs the job, reads what the coder
  submitted and reminds it when there is nothing (see "How a job hands
  back its result"), then records the row. It carries the activity policy
  for any workflow with a job in it: heartbeat timeout `stall_sec` plus a
  margin, start-to-close `timeout_sec` plus a margin, so the engine kills
  first and Temporal is the backstop, and the retry policy from settings.
  App code is imported inside `imports_passed_through()`, because settings
  load on import and the sandbox would rerun that.
- Jobs inside a workflow are child workflows (`workflows/job/child.py`):
  `run_job_with_report(job)` starts `JobWorkflow` as a child with id
  `<parent id>/<job name>`, the job name as its summary, its search attributes
  at start, and waits; `run_job_or_fail(job)` turns a job that failed for good
  into the named `JobFailed` error. `run_job_with_structured_output(job,
  schema)` is for any workflow that needs typed data out of a job: the same
  child, asked for an output of that schema; the output is in
  `outcome.output`, and a child's failure is raised again with its own type
  (`JobFailed`, `StructuredOutputNotStated`): nothing downstream can run on
  made-up values. The error carries the job's outcome (`outcome_of(error)`),
  so a caller that goes on without the job keeps its report, session id and
  spend. The caller owns the model and validates the dict with
  it. So each job has its own row in the UI and its own attributes, instead
  of overwriting the parent's job after job. See "Nesting workflows".
- `DistillWorkflow` (`workflows/distill/workflow.py`, type name `distill`) —
  see "Distill workflow": the app's steps in order, jobs through
  `run_job_or_fail` and `run_job_with_structured_output`, the fetch and
  verify activities between them.
- Defaults: job fields stay in the app's `settings.toml`, since they describe a
  job whatever engine runs it. The runner has its own `settings/settings.toml`
  for the engine's part: server address, namespace, task queue, activity
  margins, retry policy, concurrency. Precedence for a job field: CLI
  override, then app settings.
- `af run <workflow> ...` is the one verb that starts a workflow
  (`cli/run.py`, the only place the workflows are listed): `job`, `research`,
  `distill`, `tutorial`, `write_article`, `autocode`, `random_forest`. `af run` and `af run --help` list them
  with one line each, the shell completes their names, and a name it does
  not know fails with
  `unknown workflow 'x'; choose from: job, research, distill, tutorial, write_article, autocode, random_forest`
  (plus `to run a job: af run job "<prompt>"` when it looks like a prompt).
- `factory run job PROMPT [--workdir] [--provider] [--model] [--timeout-sec]
  [--stall-sec] [--context-limit-tokens] [--tools]` starts one job and
  waits; `just run` at the root. A provider with no `[providers.<name>]`
  table is refused at start (`cli/providers.py`): nothing would poll its
  coder queue, so the job would wait forever. The workdir is made absolute by the CLI and
  created by the job engine. `factory run distill URL [--root]
  [--chunk-chars] [--research-target] [--target-dir]` starts the distill
  workflow and waits. `factory runner` polls.
- Workflow ids are readable (`cli/ids.py`, one function):
  `job-<slug of --name>-<4 hex>` (`job-<4 hex>-<4 hex>` with no name),
  `distill-<slug of the url's host/last segment>-<4 hex>`,
  `research-<topic>-<target>-<4 hex>`; the slug is cut at `[cli] slug_chars`
  and `--workflow-id` still wins. Every workflow, children included, carries
  the keyword search attribute `Name` from its start: the job name, the url
  tail for distill, `<topic>/<target>` for research. `af attributes` registers
  it with the others; `af list` shows it.
- Two process roles. `af runner` (`factory runner`; many may run) polls only
  the main queue: every workflow and the quick activities, up to
  `[runner] max_concurrent_activities` (20) at once. `af coders`
  (`factory coders`; one per machine) runs one Temporal worker per
  `[providers.<name>]` table on that provider's coder queue, registering only
  `execute_job`, with `max_concurrent_activities = max_concurrent`
  (claude 1, opencode 5). A Temporal limit holds per worker, so one coders
  process makes the per-provider limits exact for the machine. It refuses to
  start when another `factory coders` process is alive
  (`other_coders.py`, a pgrep of the command); on SIGTERM it stops polling and
  lets running coder jobs finish for up to `[coders] graceful_shutdown_sec`,
  then Temporal retries what was cut off after its heartbeat timeout.
  Workflows start freely: their execute step waits in the provider's queue
  until a slot frees, and the beads tick keeps `batch_limit` as its only
  brake. `af health` lists the pollers of each coder queue, so a missing
  `af coders` shows.
- To change a limit: edit `[providers.<name>] max_concurrent` in the runner
  settings or `settings.local.toml`, then `just coders-stop && just coders`.
  A new provider needs its table too, or the cli refuses its jobs.
- Several runners share one machine: `just runners 2` starts two runner
  processes in the background (one log file each under
  `~/.local/share/agentic_factory/runner-logs/`), `just runners-stop`
  stops them by exact pid; `just coders` / `just coders-stop` do the same
  for the coders process. Every runner polls the same task queue under
  its own identity (`host:pid:sha`), so the UI shows which one ran a
  task. A code change is rolled out one runner at a time: stop one, start
  one, then the other, and work in flight stays on the runner that holds it.

### Nesting workflows

- A child workflow is for a unit with several steps that runs long and should
  be visible on its own: a job (session, submission asked, execute,
  submission read, record), a distill inside research. An activity is for one short
  call to the outside: fetch, verify, judge, a store write.
- Child ids are `<parent id>/<name>` (`child_id` in `workflows/job/child.py`),
  so they are readable and deterministic: a replay starts the same child, and
  `research-agents-t1-4f2a/distill/03-paper/wiki/2` says where it sits.
- Every child gets `parent_close_policy` REQUEST_CANCEL: cancelling or
  terminating the parent cancels its children cleanly.
- A failed child surfaces as `ChildWorkflowError`. Each caller maps it as it
  did the inline failure: fatal paths raise a named `ApplicationError`
  (`JobFailed`, or the child's own typed cause), soft paths turn it into a
  `JobOutcome` with the failure text and go on. A cancellation is raised as
  it is.
- Search attributes (`at_start`, with `Name`) and the static summary go on the
  child at start; the child upserts its own outcome, never the parent's.
- Retries live on activities, not on children: a child has no retry policy,
  its activities have theirs.
- Fan-out is `asyncio.gather` over child starts, bounded by an
  `asyncio.Semaphore` where the parent has a width setting (research's
  distills).
- Never start a workflow from an activity. The only exception is a watcher:
  the beads tick activity starts top-level job workflows, never children.

Learned from the restart test (runner killed mid-job, restarted): Temporal
failed the try with a heartbeat timeout, try 2 started with attempt 2 in
the session made before try 1, and the coder resumed it saying it would not
redo the work. Open item: killing the runner does not kill
the coder process, which kept working as an orphan until it was done. Two
tries of one session can therefore overlap; the engine should make the coder
die with the runner (process group on the same host).

## Context compaction

Two thresholds from `[job]` in settings: `compact_at_tokens` (150k) and
`context_limit_tokens` (200k). Compaction is always on and is not a job
option: the threshold is a setting, not a `Job` field, so no caller can
turn it off or move it. The kill limit stays on
the job, as it is a resource bound like the timeout. The engine computes the
context of every model turn (input plus cache read and write tokens). Above
the first it asks the coder to compact; above the second it kills the run,
`ContextPressure`, and Temporal retries with the session. Each harness says how
it compacts:

- opencode: `compacts_while_running`. The engine runs
  `opencode api --standalone session.compact` in the workdir the first time a
  turn crosses the threshold; opencode applies it at its next step, the run
  goes on, and nothing shows in the stream. Asked again only after the
  context dropped below the threshold and crossed it again.
- claude: cannot be told during a run, so `command` passes
  `--autocompact <compact_at_tokens>` (claude accepts 100k to 1M) and claude
  compacts by itself. `compact_command` is `claude -p /compact --resume <id>`,
  a run of its own (~12 s), used before a resume only.
- agy: compacts by itself at `AGY_CLI_AUTO_COMPACT_OVERRIDE`, which
  `environment` sets to `compact_at_tokens`; the stream shows it as a
  `checkpoint`, a `compaction` event here. `compact_command` is
  `agy --conversation <id> -p /compact` with the job's model.
- pi: cannot be told during a run and has no threshold flag; it compacts by
  itself near the model's own limit (settings `compaction.reserveTokens`
  below the context window), shown as a `compaction` event here.
  `compact_command` is the RPC bridge (`pi --mode rpc`, one `compact`
  command), used before a resume only — `/compact` as a `-p` prompt is
  plain text to the model and compacts nothing (measured on 1.12.0: a
  ~147k-token session compacted through the bridge read ~38k on the next
  turn).
- On a resume, the engine compacts first when the session's last known
  context (`Job.session_tokens`, from the heartbeat) is at or above the
  threshold. A small session resumes at no extra cost.
- A compaction request is best effort: it is reported as a `compaction`
  event, succeeded or failed, and the run continues either way. The kill
  limit remains the backstop.

## Job outcome

The engine only knows whether the run completed. Whether the work is done is
judged from what the run left behind. Lives in `job/stats.py`,
`job/ledger.py`, `job/usage.py`, `job/report/` and `job/outcome.py`.

1. **Stats.** The ledger counts every event as it flows past: model turns,
   tool calls and failed tool calls (the coders' error flag becomes
   `Event.error`). On `JobResult.stats`. Evidence that costs nothing.
2. **The report.** The coder submits it at the end of the job with `af
   output submit` (next section): task (one sentence), done (each item
   naming its evidence: a file, a command and its output, a test run),
   not done, problems, and a verdict `done | partial | failed`. A job the
   engine could not finish gets a report made by code
   (`job/report/failure.py`): the failure as its one problem, verdict
   `failed`. No model reads the session afterwards.
3. **The outcome.** `JobOutcome` holds the session id, the result or the
   failure text, the report, and the output when one was asked for.
   `verdict_of(outcome)` is the report's verdict, or `unknown` when the
   coder submitted none: `unknown` is the workflow's word, never the
   coder's. The `Verdict` search attribute, the `job` row and the beads
   ending all read it.

Verified on both coders: opencode's queued compaction was applied mid-run in
3 s (19 messages to 4, a structured summary first); claude's `/compact` in
print mode took the context from 22.9k to 2.6k tokens and the next resume
answered from the summary.

## How a job hands back its result

Every job ends the same way: the coder runs `af output submit <session
id>` with one JSON object, `{"report": {...}, "output": {...}}`. `output`
is there only when the workflow asked for a structured output (a workflow
that chains jobs needs typed data out of one job to start the next).
Nothing calls a model after the coder.

1. **One schema.** `submission_schema(output_schema)`
   (`job/submission/schema.py`) builds it: an object with `report` (the
   `JobReport` schema, whose verdict leaves out `unknown`) required, and
   `output` required too when there is an output schema; no other key. The
   `$defs` of both parts are hoisted to the top, so every `$ref` still
   resolves; two parts with the same def name but a different body are
   refused (`ClashingDefs`).
2. **Saved first.** The workflow makes the session, so its id is known
   before the prompt is built, and saves the schema under it
   (`output_schema` table, `ask_for_submission` activity).
3. **One prompt.** The submit request (`job/submission/prompt.py`) is the
   only end-of-job instruction, the same for every job. It shows the exact
   command with the real session id, as a heredoc:
   `<af> output submit <session id> <<'JSON' ... JSON`, says to fix the
   JSON and run it again until it prints `ok` (the last `ok` counts), and
   shows the whole schema as indented JSON, `$defs` included. A job with a
   tool allow-list gets the command added to it
   (`Harness.tools_with_command`: `Bash(<af> output submit:*)` for claude;
   opencode enforces no list, so nothing there).
4. **The check.** `af output submit <session id>` (`cli/output.py`, JSON on
   stdin or `--file`) checks the JSON against the saved schema with
   jsonschema (Draft 2020-12, `job/submission/check.py`). Valid: prints
   `ok`, saves `report` in the `report` table and, when the job has an
   output schema, `output` in `structured_output` with source `submitted`;
   each replaces an earlier submission; exit 0. Invalid: prints `invalid:`
   and every error with its path, one per line
   (`output.chapters[1].formats[0]: 'pdf' is not one of ['md', 'ipynb']`,
   `(top): 'report' is a required property`; bad JSON is one line with its
   line and column), saves nothing, exit 1. No schema for the session: exit
   2. `af output schema <id>` prints the whole submission schema, `af
   output show <id>` the saved report and output.
5. **Read, and reminded.** After the job, the workflow reads the
   submission (`read_submission`). None: it runs up to
   `[job_workflow].submit_reminders` reminder jobs
   (`job/submission/reminder.py`) in the same session, named
   `<job>/reminder`, reading again after each. A reminder's tries are
   journaled after the job's (`Job.try_offset`), so no try row is
   overwritten, and its spend is added to the outcome
   (`with_follow_up_spend`) and to the `job` row. The `session` row keeps
   the job's own prompt, without the submit request.
6. **Still nothing.** The outcome has no report and its verdict is
   `unknown`. A job asked for a structured output fails with
   `StructuredOutputNotStated`: an output cannot be made up.
7. **The engine failed.** A job that failed for good after every try is
   not reminded: its report is made by code from the failure (verdict
   `failed`), and a job asked for a structured output fails with
   `JobFailed`.

## Distill workflow

The first workflow with a chain of jobs, ported from fleet's summarise
flow: one source (YouTube, X, PDF, arXiv, article, GitHub repo) becomes a
knowledge-base entry (summary, digest, wiki pages, explainer, questions,
critical thinking, a draft X post, index) in the vault at `~/ai`.

It is split in two places, by the rule that a runner holds no domain
logic:

- `app/distill` is a second application, plain Python with no Temporal
  and no import from `agentic_factory`: the contracts the steps
  exchange (`contract.py`: `DistillRequest`, `FetchedSource`, `EntryPlan`,
  `FiledEntry`), the source fetch (`sources/`: one module per kind behind
  one `fetch`), the chunking (`chunking/`: text and repo), the
  fetch-and-chunk entry point (`fetch.py`), the check of a finished entry
  (`verify.py`), the topic list (`topics.py`), and one prompt API over
  flat `.md` templates (`prompts/`). The prompt text lives in the `.md` files and Python only
  chooses and fills: which template, which optional section, and the
  variables. The vault paths (`vault.py`) are shared settings in
  `common/factory_settings`, read as `factory_settings.vault`, since the
  research app needs the same folders. Its `settings.toml` holds the
  entry PDF limit, fetch limits (60 s per http call, 180 s per
  cli call, retry delays, throttles per tool), chunk bounds and the
  verifier's minimum size. Every function runs from a test with nothing
  else up.
- The runner holds what only Temporal needs: `workflows/distill/activities.py`
  (`fetch_source`: the app's blocking fetch on a thread, a `SourceError`
  mapped to a retryable `ApplicationError` only when it says `transient`;
  `verify_entry`: the app's check on a thread), `workflows/distill/workflow.py`
  (`DistillWorkflow`, type name `distill`) and the
  `cli/distill.py` command `factory run distill URL [--root] [--chunk-chars] [--research-target]
  [--target-dir]` command.

The workflow orders the app's steps: fetch (activity, under
`<fetch.work_root>/<workflow id>`), plan (a job with structured output,
validated as `EntryPlan`: the entry folder, slug, title, type), one wiki
job per chunk at once, digest and summary at once, explainer, questions
and critical thinking at once, then the X post (`x_post.md`: a post about
the source in the author's voice, learnt from their own posts under `[post]
x_posts`; a hook, the author's take drawn from the critical thinking, the
facts that carry it from the summary and digest, a question; no link in
the post, the link in a self-reply, a 280-character post plus a long
version of at most `[post] max_chars`, the format rules taken from the KB
topic `x_audience_growth`, for the author to review and post by hand), then the index job followed by the verify
activity; the verifier's problems go back into the next index job's
prompt, up to `distill_workflow.index_attempts` runs, after which the
workflow fails with `EntryNotVerified`. The entry's home is one of three:
with a `root` (CLI `--root`: an absolute topic folder, or a bare topic name
under the `[vault] research_topics` setting) the plan job puts the entry
directly at `<root>/<Name>/` and a last job, `file`, lists it in the topic
page `<root>/<topic>.md` and states the final path (`FiledEntry`); nothing
is moved. With a `target_dir` (CLI `--target-dir`, made absolute) the plan
job writes the entry into that folder as is; the request refuses a target
dir together with a root (two homes). With neither, the plan job derives
the shelf (the settings' research and investment folders). The root must
exist: the fetch refuses a missing topic folder, as the research run's
locate activity does. Every job
is built by `distill_job(name, prompt)`: the coder, model and limits of the
runner's `distill_workflow` table, in the vault, named `plan`, `wiki/3`,
`digest`, `index/2` and so on. A job that failed for
good raises through `run_job_or_fail`, so the chain stops where fleet
stopped. The run date the prompts carry is `workflow.now()`, so a replay
sees the same one.

### Reading a run in the UI

A distill run is some 15 child jobs plus the fetch and verify activities.
Each job is a child workflow with its own row, id `<distill id>/<job name>`
and `Name` column, so the parent's timeline shows one named bar per job and
its history stays small. Inside a job, three things make it
readable, all Temporal features, none of them history-changing:

- Every activity carries a **summary** (`execute_activity(summary=...)`),
  shown on its bar and in the event list: the job's name for the four
  activities of a job, the source URL for the
  fetch, the entry slug for the verifier, the question names for a judge.
- A job that failed for good fails the workflow as `JobFailed` with the
  name in front: `wiki/3: Stalled: no output for 600 s`.
- The workflow keeps a **progress log** on the run page
  (`workflows/progress.py`: `log(line)` appends a line stamped with the
  workflow's time to `workflow.set_current_details`, the last 80 kept):
  `- 10:41:07 fetching https://...`, `- 10:41:30 wiki pages: 3 of 9
  written; running: wiki/4, wiki/5`, `- 10:52:10 done: /path`. Every
  workflow writes to it, the job workflow too (session made, running on
  which queue, which runner and spend, reminders, failure, verdict). It
  is workflow metadata, not history, so it costs nothing on replay; the
  runner's own logging (`workflow.logger`, `activity.logger`) goes to
  stdout, never to the UI.
- A running try shows its **last event** on its pending-activity card:
  the heartbeat carries `last` (`tool Bash`, `ai -> Read, Edit`, `ai: the
  first words of the text`) besides the event count and context size.
- The run itself has a **static summary** at start: the source URL of a
  distill run, the job's name of a `factory run job --name`.

- Each workflow has a readable id (`distill-arxiv-org-2401-01234-4f2a`) and
  the `Name` search attribute, so `af list` and the UI's list show what a
  run is without opening it.

## The research workflow

The second workflow with a chain of jobs, ported from fleet's research
flow: a focus question becomes a folder of digests in the vault. One path
names everything: the request's `root` is the topic folder
(`--root`: an absolute path, `~` expanded, or a bare topic name under the
`[vault] research_topics` setting; it must exist), the topic is its
basename, the run's files land at `<root>/research/<run date>/` (the date
is the workflow's `now()`, so a rerun on the same day adds to the same
folder) and every source entry the run distills lands directly at
`<root>/<Name>/`, next to the entries of earlier runs and of plain distill
runs. The topic page `<root>/<topic>.md` lists both. Every child distill
run gets the same root. The jobs still run in the knowledge-base repo
(`vault.workdir()`).

It is split the same way distill is: the application half lives in
`app/research`, plain Python with no Temporal and no import from
`agentic_factory` or `distill`, and the Temporal composition (the
workflow that orders the steps, the distill child runs, the judge step)
lives in the runner.

- `contract.py` names what the steps exchange: `ResearchRequest`
  (topics, focus, root, counts; `topic` is the root's basename), one
  `Candidate` for every
  stage (the discover job writes it to `<run folder>/candidates.json` with a
  `Status` of candidate or in_kb; the ranking adds `scores` and moves the
  status to shortlist, reserve or rejected), `PlannedSource` (fresh, or
  linked when it has an `origin`), `ResearchPlan` (sources, subtopics,
  lenses; `fresh` and `linked` are properties), `SourceOutcome` (one per
  fresh source after its distill child run) and `ResearchedTopic` (the
  workflow's result).
- `rank.py` holds the flow's three jev questions as one plain constant in
  the shape the judge step validates (relevance, kind, authority);
  `judge_questions(focus)` fills the focus, `scored(candidate, answers)`
  turns the raw answers into `Scores`, `ranked(candidates, n_sources,
  reserve_share)` orders them: relevance first, kind then authority on
  ties; the top `n_sources` shortlist, the next share reserve, the rest
  rejected, the in-KB matches last and unscored.
- `run.py` names where a run lands (`target_dir(request, run_date)`, the
  topic page) and holds `Research`, the one state model the workflow grows
  (request, target dir, candidates, plan, source outcomes) with the
  questions the prompts ask of it: the fresh sources and outcomes of a
  sub-topic, the source count, the date range, the ranked rows the assign
  job reads, the outcome of a url.
- `ledger.py` writes the run's `sources.md` by code: one row per
  candidate (status, kind, score, source, sub-topic, folder, origin), with
  the markdown separator row, the folder as a wiki link relative to the
  run folder (`[[../../<Name>/summary]]`), the reason of a skipped source
  in its place, the origin entry of an in-KB match; `merged(existing,
  fresh)` keeps the rows of an earlier run on the same day that the new
  run did not see.
- `prompts/` holds one flat `.md` template per job (`discover`, `assign`,
  `topic`, `digest`, `overview`, `agreements`, `disagreements`,
  `open_questions`, `lens`, `index`) and one module, `prompt.py`:
  `prompt(name, research, subtopic, lens)` fills a template, `values`
  collects every variable any template names, with the tables (the ledger,
  the source resolution, the linked entries) rendered there as strings,
  every table with its separator row and the entry links already resolved
  for the depth of the file the job writes (`$up` is `../..` from the run
  folder, one more for `lenses/`, two more for `topics/NN-x/`).
- Its `settings.toml` holds the shortlist size, the reserve share, the
  lenses, the candidate count bounds and the abstract limit. Every
  function runs from a test with nothing else up.

The runner half lives in `runners/temporal_agentic_factory/workflows/research/`:
`activities.py` (`locate_target`: the root checked to be an existing
folder, then `<root>/research/<run date>/` made; `read_candidates`: the discover
file read back and validated; `write_ledger`: `sources.md` written and
merged by the app's `ledger` module before the index job reads it), `workflow.py` (`ResearchWorkflow`, type name
`research`); the `factory run research` command is `cli/research.py`. The workflow is a short
story of one small function per stage over the app's `Research` state and
holds no domain logic: it converts the app's question dicts to judge
questions and the judge's answers to plain values, nothing more. There is
no human gate: the plan goes straight from the assign job to the source runs.

```
run folder `<root>/research/<date>` (locate activity)
discover (planning job, states the candidates file) + read it (activity)
ranking (one judge step per fresh candidate, all at once)
assign (planning job, states the plan)
sources (one child distill run per fresh source, at most
    `sources_at_once` at once; a dead source is skipped, never fatal)
topic digests (one job per sub-topic, all at once)
aggregates (digest, overview, agreements, disagreements and
    open questions, all at once), then lenses (one job per lens, all at once)
ledger (activity: sources.md written by code)
index (job, reads the run's files and the ledger, states the hub index,
    lists the run in the topic page)
```

Every job is built by `research_job(name, prompt, planning=False)`: the
coder, model and limits of the runner's `research_workflow` table, in the
vault, named `discover`, `topic/01`, `lens/tech` and so on. The two
planning jobs (discover, assign) pass `planning=True` for the table's
`planning_provider`/`planning_model` and the longer `planning_timeout_sec`:
searching the web and assigning from scores wants the stronger model, while
the writing jobs ride the subscription coder. One helper, `written(stage,
prompts)`, runs a named set of jobs at once and keeps the status line.
Each distill child run has id `<research id>/<source key>` and the url
tail as its `Name`; its own jobs nest one level further down.
A child distill run that failed becomes a `skipped` ledger row with its
reason; the workflow never fails because one source did. Status lines and
job names label the run in the UI the way distill's do. The table also
holds `sources_at_once`, and `[locate_activity]` and
`[candidates_activity]` bound the two short activities.

`factory run research TOPICS --focus FOCUS --root ROOT
[--n-sources] [--lenses] [--date-from] [--kinds] [--detach]
[--workflow-id]` starts one run and waits, printing the `ResearchedTopic`
as JSON; the run is named `<topic>/<date>`:

```
factory run research agents,safety \
  --focus "What can coding agents do for literature review, for researchers?" \
  --root agents --lenses tech,ai
```

## Tutorial

A topic becomes a tutorial in the vault at `knowledge/tutorials/<name>/`:
numbered chapters (`NN_<slug>.md` and/or `.ipynb`), a runnable `project/`
when the topic needs code, and an `index.md`; one line is added to
`knowledge/tutorials/index.md`. Nothing is committed. `--root <path>` lands a
run elsewhere, as `<root>/<name>/` with its line in `<root>/index.md`; left out,
the root is `knowledge/tutorials` in the vault (`[tutorial] root`).

The application half lives in `app/tutorial`, plain Python with no Temporal
and no import from another app:

- `contract.py`: `tutorials_dir()` (the default root), `TutorialRequest` (topic, name, root, formats, level,
  review_rounds, a `Coder` per role: designer, writer, reviewer; left-out
  fields come from settings), `TutorialPlan` and its `Chapter`s (number,
  slug, title, spec_path, formats, outputs), `Review` (passed, problems),
  `Finished` (index path, fixes), `Spend` and the outcomes
  (`ChapterOutcome`, `TutorialOutcome`).
- `plan.py`: `plan_problems(plan, allowed)`, every reason a plan cannot be
  built (no chapters, repeated numbers, slugs, specs or outputs, a spec not
  under `specs/`, an output outside the folder or on a file another stage
  writes, a missing `NN_<slug>.<format>` output).
- `review.py`: `after_review(review, rewrites, review_rounds)`: done when it
  passed, rewrite while rounds are left, failed after.
- `run.py`: `located_dir` (the
  folder made with its `specs/`, refused when it holds files) and
  `Tutorial`, the state the workflow grows.
- `prompts/`: one self-contained template per job (`name`, `design`,
  `write`, `rewrite`, `review`, `finish`) with `house_style.md` pasted in;
  every path in them is absolute.
- `settings.toml`: root, levels, formats, review rounds, the rules file, the
  notebook recipe and the two examples, the notebook command and its per-cell
  timeout, the naming and finish timeouts,
  and one table per role (provider, model, timeout, stall).

How to teach is not in this repo. The rules live in the knowledge base,
`skills/tutorial/rules.md` in the vault (`[tutorial] rules`), and are edited
only there; the design, write, rewrite, review and finish prompts name that
file as an absolute path (`$rules`) and say to read it first and follow it
(the reviewer checks against it). `house_style.md` keeps only how the files
look: folder layout, headings, `project/`, real output under what is shown,
notebooks that run, secrets, fixed settings, diagrams and tables. Two
read-only models sit in the vault too: `style_example`
(`knowledge/tutorials/grafana`, folder layout and house style) and
`teaching_example` (a notebook built by the rules, how to teach). The rules
and both examples are joined to the vault's workdir, never to the run's
root, so `--root` does not move them.

The writers run at the same time and each sees only the plan and its own
spec, so the designer decides everything they share: the levels tree (level
0 the big picture, each lower level zooming into one piece and answering
one question), the ONE running example (data and task, concrete enough
that every writer builds the same thing; its data and helpers scaffolded
in `project/`), the terms, and per chapter what it introduces and what it
may assume. Chapter 00 is the quick grasp plus the whole thing running once
at the smallest size. Each spec carries its place in the tree, the ideas it
introduces in order (simple, medium, complex), the critical points to mark
and the 2-4 ideas to carry forward. The reviewer adds teaching checks to
the structure ones (used before explained, more than one new thing per
step, callouts, results interpreted, limits, the running example, the
carry-forward ideas); the finish job checks the running example and terms
across chapters and opens the index with the quick grasp. The structured
plan the workflow parses is unchanged: all of this is in `plan.md` and the
specs.

Notebook chapters follow the KB notebook recipe, `skills/tutorial/notebook.md`
in the vault (`[tutorial] notebook`, `$notebook`), named by absolute path in
the write, rewrite and review prompts. Only its parts for building a new
notebook apply (hide plumbing in the helper module, build with a script,
execute in place and prove it, the checks of validate); its inventory, report
and backup parts are for rebuilding an old notebook and are left out. The
writer prompts spell out the must-haves rather than trust the coder to read
the file: a setup cell that finds the project root (the `pyproject.toml` the
designer scaffolds) from any working directory and `importlib.reload`s the
helper module; the notebook built by an `nbformat` script kept in a temp dir
outside the tutorial; every number in the prose matching an output after the
final run and honest provenance (md chapters too); a fallback printing which
path ran; helpers smoke-tested, with a test in `project/tests/` for each
helper whose number the prose relies on. The reviewer checks the same: a
number no output shows, an unsupported provenance claim, a hidden fallback or
silent contradiction, a missing setup cell, a helper number with no test.
Every notebook run gets `--ExecutePreprocessor.timeout=<notebook_cell_timeout_sec>`
(600) appended to `notebook_command`, below the writer's and reviewer's
`stall_sec` (900). The last chapter the designer plans is a wrap-up: what the
full topic covers beyond the tutorial, a short summary, a "questions you may
still have" FAQ and a few one-change exercises; the index lists it like any
other chapter.

The runner half lives in `runners/temporal_agentic_factory/workflows/tutorial/`:
`activities.py` (`locate_tutorial`, bounded by `[tutorial_locate_activity]`)
and `workflow.py` (`TutorialWorkflow`, type name `tutorial`); the command is
`cli/tutorial.py`. Every job is a child job workflow, as in research:

```
name (designer coder, states the folder name; only when --name is left out)
folder (locate activity: refused when it exists and is not empty)
design (states the plan; writes plan.md, specs/NN_<slug>.md, project/ when needed)
    the plan checked in the workflow: a bad plan stops the run (BadPlan)
every chapter at once:
    write/NN, review/NN (states passed, problems)
    rewrite/NN/1, review/NN/1, ... while review_rounds (2) last
    still failing: the chapter is marked failed, the others carry on
finish (consistency pass, index.md, the line in the tutorials index)
```

A writer job that failed for good, or a review job that stated nothing, is
a failed review for that round. The outcome lists every chapter with its
status, rewrites and last problems, plus the cost and tokens summed per
chapter and in total. There is no human gate.

```
af run tutorial "Grafana dashboards for beginners" --name grafana --formats md,ipynb --level beginner
```

waits and prints the `TutorialOutcome` as JSON; `--detach` prints the
workflow id. `--review-rounds` and `--<role>-provider`/`--<role>-model`
override the settings.

## Write article

A sketch (an outline or notes) or just a topic becomes a researched article
in the vault at `knowledge/media/<date>-<name>/`: `sketch.md` (the request's
sketch, verbatim), `research/<nn>_<slug>.json` (what each research job
found), `index.md` (the materials under the sketch's topics and subtopics)
and `article.md`, plus a line in `knowledge/media/index.md` and a link from
the topic page `research_topics/<topic>/<topic>.md`. New web materials are
distilled into `research_topics/<topic>/`. Nothing is committed. The
article is written by the KB rules file `skills/writing/article.md`
(`[article] rules`), which applies `skills/tutorial/rules.md`; the evals
article (`[article] example`) is the model of tone and shape.

The sketch leads. The structure job maps one heading (layer, topic) of the
sketch to one section, in the sketch's order, and carries the author's text
for it verbatim as the section's `notes`; it does no research and puts no
citation or number into a point the sketch lacks. Each section has a `kind`:
`explain` (the author wrote the content: the notes are the text, research
adds at most `materials_per_explain` (2) references, the writer adds no
claim and keeps the author's phrasing, examples and first person), `research`
(the sketch only named it: researched and written by the rules file as
before) or `pointer` (a short summary of an article the KB already has plus
its link, `pointer_to`; no research job). Lines of the sketch addressed to
the writer ("1-2 references per layer", "style like the evals article",
"summary only, I insert the link") go verbatim into `author_instructions`,
which every later job sees and which beat the rules file. What looks wrong
in the sketch is never corrected silently: it goes to `notes_to_author`,
which the writer copies into `notes_to_author.md` beside the article (with
its own fact-check notes under a second heading) and the outcome returns;
the article itself never carries notes to the author. A section the sketch lacks is `added` (kind `research`)
and listed in the outcome's `added_sections`.

The application half lives in `app/article`, plain Python with no Temporal:
`contract.py` (the request, `ArticleStructure` and its `Section`s with
their `SectionKind`, `Material`, the planned and filed materials, `Indexed`,
`Written`, `Spend`, `ArticleOutcome`), `structure.py` (the checks a
structure must pass: an explain or pointer section carries the author's
notes, an added one is researched), `grade.py` (the judge's relevance and
authority questions, the grade, the best `materials_per_section` (3) for a
research section, `materials_per_explain` (2) for an explain one, none for a
pointer, at or above `min_relevance` (0.5), KB entries first on ties),
`run.py` (the state, the folder made, every kept material named once as
`kb-NN` or `src-NN`) and `prompts/`.

The runner half lives in `runners/temporal_agentic_factory/workflows/article/`:
`activities.py` (`locate_article`, `read_materials`) and `workflow.py`
(`ArticleWorkflow`, type name `write_article`); the command is
`cli/article.py`. Each role has its coder in the app's settings:

```
topics (activity: the research_topics folders that exist, listed for the structure job)
structure (Fable: one section per sketch heading with kind, question, points and the author's
    notes verbatim; author_instructions; notes_to_author; no research of its own; the topic
    one of the listed folders, or a new one with topic_title and topic_desc)
    the structure checked in the workflow: a bad one stops the run (BadStructure), a new
    topic without a description too
folder (locate activity: a new topic folder made as `ai add topic` makes it, page and index
    bullet included; refused when the article folder holds an earlier run's files,
    sketch.md, article.md or research/*.json; the author's own prep there, notes, a
    draft index.md that the links job extends, surveys under research/, is kept)
research/NN, every explain and research section at once (opus: KB first, then the web;
    references only for an explain section; writes research/NN_slug.json)
    a research job or file that failed is a section with no materials; a pointer has no job
judge (jev: relevance and authority of every material for its section, all at once)
    the best kept per section by its kind; a KB entry is linked in place, a web one distilled
child distill runs (at most [article_workflow] sources_at_once, 3); a dead one is skipped
links (opencode: index.md, materials under each section heading, relative links)
write (Fable: article.md from the author's notes per section, the materials in support;
    the media index line, the topic page link; notes to the author in notes_to_author.md beside it)
```

```
af run write_article "How to evaluate agents" --topic evaluation_and_benchmarks
af run write_article --sketch-file ~/notes/agent-memory.md --detach
```

waits and prints the `ArticleOutcome` as JSON; `--detach` prints the
workflow id. `--name`, `--topic`, `--date`, `--media`, `--root`,
`--materials-per-section` and `--<role>-provider`/`--<role>-model` override
the settings.

## Random forest

A list-type task (bugs, risks, ideas, facts) is asked many times under small
variations, and the answers are merged: each item is counted, how many
distinct trees returned it, per model and per wording. As a random forest
does in ML, many varied answers and a count say more than one. It does not
change files, and it is not for an essay. A **tree** is one model answering
one wording of the task once (`models x wordings x executions` trees). An
**item** is one thing a tree returned. A **finding** is an item with an id
(`f1`, `f2`, ...). A **merged item** is a group of findings that mean the
same thing. A tree is never called a run: in this repo a run is one
execution of a workflow.

The application half lives in `app/random_forest`, plain Python with no
Temporal: `contract.py` (the request, wording, tree, finding, merged item,
votes and outcome), `forest.py` (the trees and the state the workflow
grows), `merge.py` (check and repair the grouping), `count.py` (counts per
item, model and wording, and the rare rule), `decide.py` (which votes count
and what they decide),
`report.py` (`result.json` and `report.md`), `worker.py` (each worker's
record as files under `workers/`), `folder.py` (opens a run's output
folder), `prompts/` and `settings/`
(`[random_forest]`, `[rephraser]`, `[merger]`, `[tree]`, `[checker]`).

The runner half lives in `runners/temporal_agentic_factory/workflows/random_forest/`:
`activities.py` (`open_folder`, `save_worker`, `save_answers`, `save_report`) and `workflow.py`
(`RandomForestWorkflow`, type name `random_forest`); the command is
`cli/random_forest.py`. Child jobs are named `tree/<model>/w1/e1` and
`check/<model>`.

```
open the output folder (refused when it already holds a run or cannot be
    written to, before any model is paid)
rephrase (llm step: wordings 2..N; wording 1 is always the author's own
    text, so variations = 3 asks for 2 rewrites and variations = 1 makes
    no call)
trees (one coder job per tree, model x wording x execution, all submitted
    at once and limited by the provider's coder queue; each runs in workdir,
    read-only by instruction, and states its items as structured output; a
    failed tree is recorded, not fatal, and no answers at all is NoAnswers;
    a tree whose own verdict is `failed` is a failed tree, a `partial` one
    counts and is noted;
    the answers are saved to answers.json before anything else)
merge and count (llm step groups finding ids only; code checks that every
    id is in exactly one group, asks again with the problems, and after the
    last attempt repairs the best grouping itself and records it; code counts
    distinct trees per item, per model and per wording)
check (one or more parallel coder jobs per model — split into batches of at
    most `[checker] max_items` rare items, each batch seeing common and
    earlier rare items as one-line duplicate context — checks rare items in
    workdir, says why each was rare and votes keep or drop; more than half of
    the checkers asked say keep: kept, more than half say drop: dropped,
    anything else: disputed, for the human; other items are common)
report (result.json with everything, and report.md for a human)
```

Rules:
- Trees never see each other's answers; independent answers and different
  models keep diversity that talking agents lose (the KB's
  `DiversityCollapseMultiAgentLLM` paper says the same from the other
  side). The output folder may not be inside `workdir`, nor `workdir`
  inside it.
- The merger only groups finding ids; code checks the grouping and counts.
  A grouping with a missing id, a repeated id or an unknown id is asked
  again with the problems; after the last attempt code repairs it and the
  repair is recorded in the result.
- Counts are kept per model and per wording. An item at "6 of 12" can be 6
  of 6 for one model and 0 of 6 for the other, so one total would hide which
  model found it.
- An item is rare when at most `rare_share` (0.34) of the answered trees
  returned it, or when only one model (or only one wording) did while two or
  more answered.
  Rare items are checked, never dropped by count, and nothing is deleted:
  dropped items stay in the report with the reasons.
- A vote is not counted when it makes no sense: keep without `valuable`,
  drop as `valuable`, or drop as a `duplicate` that does not name a
  common item or a rare item listed earlier. So of two copies of one finding
  only the later can go as the duplicate. The report shows such votes, and
  the rare items a checker was silent on.
- Each tree self-estimates every item's `importance` (`critical`,
  `important` or `minor`), counted per distinct tree in `by_importance`
  (highest importance wins when one tree lists the item twice); checkers
  also estimate `importance` independently when voting `keep` on a rare item.
- What went wrong without stopping the run (a failed rephrasing, a repaired
  grouping, a half-done tree, a record that was not saved) is under `Notes`
  in the report.
- Wording 1 is always the author's own text; `variations = 1` makes no
  rephrase call.

```
af run random_forest "<task>" [--prompt-file] [--models a,b]
  [--variations 3] [--executions 2] [--workdir .] [--output-dir]
  [--rare-share 0.34] [--detach] [--workflow-id]
```

waits and prints the outcome as JSON (where the files are, how many trees
failed, how many items each decision got, the spend); `--detach` prints the
workflow id. It writes
`answers.json` (the trees' answers), `result.json` (everything) and
`report.md` (for a human) to the output folder, default
`~/.agentic_factory/random_forest/<workflow id>`, and every worker of the
run (the rephraser, each tree, each merge attempt, each checker) also
leaves `workers/<name>.json` (its full record: its prompt, to which af adds
the submission instructions, output as submitted, its own report, session
id, failure, duration and spend) and the
same name `.md` for a human there, each saved as soon as that worker ends,
failed or not, so a run that breaks or is cancelled later keeps them. A model is
`[provider:]model`, e.g. `claude:haiku,opencode-go/muse-ember-1.1`. The
runner's table is `[random_forest_activity]`.

Known limits: list-type tasks only; read-only is asked for, not enforced,
since opencode has no tool allow-list; one merge call holds every finding,
so very long lists may need splitting later; only the wording varies,
varying the context is a later step.

## Autocode

A feature spec becomes tested, committed code on the branch
`autocode/<feature>` of a git repo, ported from fleet's autocode. The docs
land in `docs/<feature>/` (`REQUIREMENTS.md`, `failures/<unit>.md`), the
tests in `tests/<feature>/<unit>/` plus `tests/<feature>/main/` for the
end-to-end ones. Code, not a coder, runs git, the tests, the red/green
checks and the test lock: a coder never runs a git command that changes
anything, and its scratch goes in `.local/` (kept out of git through
`info/exclude`). Every stage that changed files is one commit; nothing is
pushed.

The application half lives in `app/autocode`, plain Python with no Temporal
and no import from another app:

- `contract.py`: `AutocodeRequest` (repo, feature slug, spec as a file's
  absolute path or the text, provider, model, review_model; left-out fields
  come from settings), `Requirements` and its `Unit`s (`M<n>` a shared
  module, `R<n>` a requirement, each with the ids it builds on, checked for
  a buildable order), `Commands` (test, test_dirs, lint, typecheck),
  `Findings`, `Check`, `Ran`, `Commit`, `Gate`, `Spend` and the result
  `Autocoded`.
- `order.py`: `waves(units, parallel)`: one unit per wave, or with
  `parallel` the shared modules first, then the requirements, each wave the
  units whose `after` is built.
- `run.py`: where a run's files land and `Autocode`, the state the workflow
  grows, with the checks it runs (one per unit, red, suite, gate).
- `written.py`: the files a stage was to write that are missing, the test
  folders that hold no test file.
- `lock.py`: a sha256 per test file, and what changed against the locked set.
- `git.py`: the branch (refused off a clean tree or outside a repo) and one
  commit per stage, made only on the feature branch, skipped when nothing
  changed.
- `command.py`: one of the repo's commands run with a timeout; its exit
  code and output tail.
- `prompts/`: one template per job, `rules.md` pasted into each.
- `settings.toml`: provider, model, review model, job timeout and stall,
  implement, gate and resubmit attempts, test and git timeouts, the output
  tail.

The runner half lives in `runners/temporal_agentic_factory/workflows/autocode/`:
`activities.py` (branch, commit, check, missing files, folders without
tests, test hashes, bounded by `[autocode_activity]`) and `workflow.py`
(`AutocodeWorkflow`, type name `autocode`); the command is
`cli/autocode.py`. Every job is a child job workflow:

```
branch (activity: autocode/<feature>, checked out or made; a dirty tree stops the run)
requirements (states the units in build order; writes REQUIREMENTS.md)        commit
failures/<unit> (every unit at once)                                           commit
baseline (states the repo's commands; its test command must pass, else BaselineRed;
    the old tests are its test folders without tests/<feature>, cut out by code)
scaffold (stubs only)                                                          commit
tests/<unit> (every unit at once), e2e (tests/<feature>/main)                  commit
red: the old tests green, every new test folder red; then the tests are locked
implement/<unit> in waves; red: implement/<unit>/fix/<n> in the same session,
    up to implement_attempts (3); the lock checked                            commit per unit
align (the code against the spec); the suite green, the lock held              commit
review (review_model, states code and test findings); review-fix on the code   commit
    ones; test findings go to the result for the human (tests are locked)
gate: lint, typecheck, full suite, feature tests; gate/fix/<n> up to
    gate_attempts (2)                                                          commit
```

Every job's verdict must be `done`, else the run fails (`JobNotDone`). A
stated output is validated in the workflow, and an invalid one is asked
again in the same session (`<job>/resubmit/<n>`, up to resubmit_attempts),
since `af output submit` checks the JSON schema only. Every failure is a
non-retryable `ApplicationError` typed by what went wrong (`BaselineRed`,
`FilesMissing`, `TestsMissing`, `TestsGreenBeforeCode`, `UnitRed`,
`SuiteRed`, `TestsChanged`, `GateRed`, ...). With `parallel` the units of a
wave share one work tree, so their commits are taken one at a time. The
status line names the stage throughout.

```
af run autocode --repo ~/git/app --feature csv-export --spec ~/specs/csv_export.md
```

waits and prints the `Autocoded` (repo, branch, commits, units, findings,
test_findings, spend, gate) as JSON; `--detach` prints the workflow id. `--provider` and
`--model` override the settings; `--model` leaves the review on its own
model unless a provider is given.

## Submitting tasks

A coder task is a bead in the one beads database af owns, at `[beads].home`
(`~/.agentic_factory/beads`). Every `bd` call runs with that folder as its
cwd, so the database never depends on where a command is started.

1. `af beads init` once: makes the folder and runs `bd init` there with the
   prefix `af`. A second run changes nothing; it prints the path.
2. `af beads add "Fix the flaky test" --workdir ~/git/repo --provider opencode
   [job options] [--priority 0-4] [--body TEXT | --body-file F]
   [--after ID]... [--parent ID] [--label L]... [--type T] [--id ID]` adds an
   open bead in one `bd create` call and prints its id only.
3. The poll schedule (`af beads start`, see below; `af beads poll --once`
   runs one tick in the cli while debugging) fires a tick every 30 s that
   takes ready beads by priority
   (`bd ready --sort priority`, up to `[beads_poller] batch_limit`), claims
   each one and starts its job workflow `bead-<id>-<attempt>`.
4. Watch it with `af list` or the Temporal UI (the Name column is the job's
   name, the bead id unless set). The next tick after the workflow ends
   closes the bead or blocks it (below).

**Job parameters.** A bead carries the same job options as `af run job`:
`provider`, `model`, `name`, `workdir`, `tools`, `timeout_sec`, `stall_sec`,
`context_limit_tokens`, and `structured_output` (a JSON schema; when it is
there the bead runs the job-with-structured-output workflow). They live in
one bd metadata key, `af_job`, a JSON object. The prompt is never one of
them: it is the bead's title and description. They can also be written as a
front matter block at the very top of the description, cut from the prompt:

```
---
provider: claude
timeout_sec: 1800
tools: Read,Edit,Bash
structured_output: {"type": "object", "properties": {"ok": {"type": "boolean"}}}
---
The rest of the description is the prompt.
```

A value that starts with `{`, `[` or `"` is JSON; any other value is the
text. Precedence, lowest first: Job's defaults (the settings) < front matter
< `af_job`. `name` defaults to the bead id; `workdir` is required (absolute,
`~` expanded, an existing folder); the provider must have a
`[providers.<name>]` table. A bead whose parameters have an unknown key or a
wrong value, or that misses one of these, stays open: the tick summary says
why every tick, and the bead gets one `[af] skipped: ...` comment per
distinct reason.

`af beads add` writes only the job options given (`--workdir` also reads as
`--cwd`; `--tools` is comma-separated; `--structured-output` is inline JSON
or `@file`), and checks them, the provider included, before the bead is
created. `af beads set ID [job options]` merges the options given into the
bead's `af_job`; it is refused once the bead is in_progress or closed, as
its job then runs or ran.

**Chains.** `--after ID` (repeatable) makes the new bead depend on another,
set in the same `bd create` call (`--deps`); `bd ready` leaves a bead out
until everything it depends on is closed, so a chain runs one step after
the other with nothing in af to track it. `--parent` puts the bead under an
epic, `--label` (repeatable) and `--type` pass to bd, `--id` picks its id.

**A failed step stops its chain.** When the workflow ends COMPLETED, the
bead is closed (one `[af] done: ...` comment) only when the job outcome has
a result, a report, and the report's verdict is `done`. Anything else, and a
workflow that ended FAILED, TIMED_OUT, TERMINATED or CANCELED, marks the
bead blocked with one `[af] blocked: <why>` comment. A blocked bead leaves
in_progress, so no later tick comments on it again, and its dependents stay
unready. The status is changed before the comment, so a failed change is
retried next tick without a second comment.

**Retry.** `af beads retry ID [--reason R]` takes a blocked bead: it
comments `[af] retry[: R]` first, then sets the bead open. The next tick then
spawns it again as attempt n+1, `bead-<id>-<n+1>` (n counts the
`[af] workflow` markers so far), so the old run is never reused. Reconcile
reads the latest marker after the latest retry. The comment goes first so a
tick that spawns between the two steps still writes its marker after it.
A bead can be fixed with `af beads set` while it is blocked, then retried.

**The rest of bd.** `af beads bd <args...>` runs `bd <args...>` in the
beads home with the arguments untouched (`--help` and `--` included) and
passes stdout, stderr and the exit code through. Any `af beads <cmd>` that af
does not define is forwarded the same way (`af beads dep tree af-1`). af's
own names win (`init add set retry list show close ready poll start stop
restart status bd`); `af beads bd status` reaches bd's own status.
`af beads list`, `af beads show ID` and `af beads close ID [--reason R]`
print what `bd` prints (`--json` passes through for list and show). Every
command on the database, `ready`, `poll` and `start` stop with one line
naming `af beads init` while the folder holds no database.

## Beads poll schedule

A Temporal Schedule, `[beads_poller] schedule_id` (`beads-poll`), pulls the
beads: every `interval_sec` (30 s, two checks a minute) it starts one
`beads_poll` run, `beads-poll-<time>`. The UI shows one schedule row with its
next run, and the Workflows list keeps only the newest poll runs because the
cleaner (below) deletes the rest. It replaced a long-running `beads_watcher`
loop (see DECISIONS.md); the first schedule (every 10 s) had been dropped for
flooding the UI with 8,600 runs a day, which the cleaner now prevents.

- **One run, one tick** (`watchers/beads/workflow.py`): run the tick activity
  (`BeadsPollActivity.poll`, which calls `poll_once`) and return its
  `PollSummary` as the run's result, so the UI shows what the tick did. A
  tick that fails after its retries fails the run: a red row in the UI. No
  loop, no sleep, no query, no trim. Its timeout (`tick_timeout_sec`) travels
  in the schedule action's input (`PollConfig`), so a settings change takes
  `af beads restart`.
- **No stacking.** The overlap policy is SKIP: a tick still running when the
  next one is due makes the schedule skip it.
- **Commands.** `af beads start` creates the schedule, or replaces the one
  there, and terminates the old `beads-watcher` workflow if it still runs
  (NOT_FOUND means nothing to do); it also registers missing search
  attributes for the spawned jobs. `af beads stop` deletes the schedule (a
  missing one is fine; spawned jobs keep running), `af beads restart` is stop
  then start, and `af beads status` prints whether the schedule exists, is
  paused, its interval, its next run time and its last run's id, status and
  one-line result (`spawned 1 closed 0 blocked 0 released 0 skipped 0 errors 0`,
  or `tick failed: ...`). `af health` has a `beads_schedule` field, with a
  warning when the schedule is missing or paused. The beads poll is
  disabled: `just runner` and `just runners` do not start it any more;
  run `af beads start` by hand to re-enable it.
- **Deploying it.** After the upgrade from the long-running watcher, run
  `af beads restart` (or `af beads start`) once: it replaces the old watcher
  with the schedule. Until then the old watcher is stuck and pulls nothing,
  as the runner no longer registers `beads_watcher`.
- **One lifecycle for every schedule.** Building an every-N-seconds schedule
  with SKIP, create-or-replace, delete (NOT_FOUND by status code means
  nothing to delete) and describe with the last run's one-line result live
  once in `schedules.py`; the beads poll and the cleaner each add only their
  workflow, input and result line.

## Cleaner

A second Temporal Schedule, `[cleaner] schedule_id` (`cleaner`), keeps the
Workflows list short: every `interval_sec` (43,200 s, twice a day) it starts one `cleaner` run,
`cleaner-<time>`, overlap SKIP. The run is one activity (`clean_history`)
that applies every rule and returns a `CleanSummary` as the run's result: per
workflow type, how many completed and failed runs it deleted and how many
calls failed. `af cleaner status` shows it in one line
(`beads_poll: completed 1 failed 0 errors 0; cleaner: ...`).

- **Rules, one per workflow type**, in `[[cleaner.rules]]`
  (`workflow_type`, `keep_completed`, `keep_failed`, `delete_older_than_days`).
  `beads_poll` keeps its newest 1 completed and 3 failed runs, and `cleaner`
  the same for itself, so it cleans its own runs too; `job`, `distill`,
  `research`, `tutorial`, `write_article`, `autocode` and `random_forest` keep their newest 10
  completed and 10 failed runs. Completed means status Completed or
  ContinuedAsNew; failed is any other closed status (Failed, TimedOut,
  Terminated, Canceled), so a broken tick stays visible for a while. Newest
  is by close time (start time when a run has none). A run older than
  `delete_older_than_days` (3 days for every rule) goes whatever the keep
  counts. A running run is never touched, so the clean that is running never
  deletes itself.
- **What it deletes.** For each rule it lists the closed runs of that type
  (`WorkflowType = '<type>' AND ExecutionStatus != 'Running'`), picks the
  ones beyond the keep counts plus every run older than `delete_older_than_days`
  with a pure function (`cleaner/rules.py`, tested without Temporal) that drops
  any row of another type or still running, and deletes each by its run id.
  A typo in a rule can never delete jobs: the type name must be plain (letters,
  digits, `_.-`) so it cannot change the query, and every row's type is checked
  again. Temporal's namespace retention (24 h on the dev server) still removes
  anything the cleaner did not, e.g. a type with no rule.
- **At most `max_deletes` per rule per clean** (100), oldest first; the rest
  are counted as `left` in the summary (`... errors 0 left 1200`) and go in
  later cleans. A delete only queues a task on the server: the run stays
  listed until that task is done, so the next clean asks again for the same
  run. Without the cap each clean re-requested every old run, the dev
  server's task queue grew faster than it drained (1.5 M tasks, ~2,500 added
  a minute against a few hundred done) and no run ever went away.
- **Best effort.** A failed listing or delete is logged and counted in the
  summary's `errors`, never raised; the next run catches up.
- **Rules travel in the input.** The schedule's action carries the rules and
  the delete cap and the activity timeout (`CleanConfig`), so a run's behaviour is fixed when it
  starts and a settings change takes `af cleaner restart`.
- **Commands.** `af cleaner start` creates or replaces the schedule,
  `stop` deletes it (a missing one is fine), `restart` is stop then start,
  `status` prints the schedule and its last run's line, and `run` does one
  clean now in the calling process with the configured rules and prints the
  summary. `af health` has a `cleaner_schedule` field, with a warning when it
  is missing or paused. `just runner` and `just runners` run
  `af cleaner start` with the runners, a warning if it fails.

## Materialization

What a job did must outlive the try that did it: a retry, a runner restart
or a judgement after the fact all need the events of every try. They live in
Postgres, through `common/factory_store` (package `factory_store`): the
schema (SQLAlchemy Core), the migrations (alembic) and one small async
`Store` API. The app and the runner both write through it; it imports
neither.

Tables, one job = one session:

- `session` — the coder's session id (the job's key), provider, model,
  workdir, prompt, created_at. Written by the `create_session` activity.
- `attempt` — one row per try: attempt number, started_at, ended_at,
  outcome `running | done | failed`, failure text, the try's totals
  (input, output, cache read and cache write tokens, cost, duration,
  turns, tool calls, tool failures; flat columns so sql can sum them) and
  the `JobResult` as json (`{}` on failure). Opened by the journal
  callback's `on_start`, closed by its `on_end`, on success, on a
  `JobFailed` and on cancellation, with what the engine's ledger counted
  so far. A try still marked running when a later try of the session
  starts died with its runner; the store closes it as abandoned then.
- `event` — one row per event, the whole `Event` as json (`raw` line
  included), with the try it belongs to and the coder's timestamp. Written
  by `JournalCallback` (`callbacks/journal.py`), one of the job activity's
  callbacks next to heartbeat and log. The row id is the order of the
  session across tries and runner restarts; a sequence number kept in
  memory would restart with the process, and timestamps from two tries
  can overlap when an orphaned coder is still writing.
- `report` — the `JobReport` the coder submitted, and its verdict as a
  column. Written by `af output submit` on a valid submission; a later one
  replaces it. A job whose coder submitted nothing has no row.
- `output_schema` — for every job: the submission schema, keyed by session
  id, saved before the coder starts so `af output submit` can check
  against it.
- `structured_output` — for a job a workflow asked a structured output
  of: the submission schema it was checked against, the output, and where
  it came from (`submitted`; older rows `last_message | conversation`).
  Written by `af output submit` on a valid submission (a later one
  replaces it); a job whose output was never submitted has no row.
- `job` — one row per workflow run, written last: first try's start, end
  time, number of tries, outcome `done | failed`, failure text, the
  totals summed over every try (same columns as `attempt`), the result as
  json and the report's verdict (`unknown` without one). The one row to query when the question
  is what a job cost or how it ended; the tries are the detail.

The flow in the runner: `create_session` → `start_session`; each
`execute_job` try → `start_try`, events, `finish_try` (all three from the
journal callback); the coder's `af output submit` saves the report (and
the output); then `record_job` sums the tries into the `job` row. A
failed record is not fatal. `JobWorkflow` returns a `JobOutcome`: session
id, result or failure text, report, output.

Postgres runs from `docker-compose.yml` (`just db` starts it and applies the
migrations, `just db-stop` stops it, the data stays in a volume). Tests use an
in-memory SQLite through the same schema, so no test needs the database.
The url is the shared setting `store.url` in `common/factory_settings`
(override with `AF_STORE__URL`); the runner and the migrations read the same value.

## Settings

Every default lives in `agentic_factory/settings/settings.toml`: job limits, the
default provider of jobs, each harness's default model, the judge step's
client.
`settings/load.py` loads it with dynaconf and validates it into the pydantic
models of `settings/model.py`, so code reads `settings.job.timeout_sec`, never a bare key.
The runner package repeats the pattern for its own `[temporal]`, `[runner]`,
`[cli]`, `[beads]` (the beads database's home) and activity tables. The loader itself lives once, in
`common/factory_settings` (`load(model, folder)`), which also holds the
values more than one package needs: the store's url in `[store]`. Every
settings model is a `Table` with `extra="forbid"`, so a misspelled key in a
toml file or an `AF_` variable is refused on load instead of ignored.
The runner's `[job_workflow]` holds `submit_reminders`,
`[submission_activity]` the submission activities' timeout and retries.
Overrides, in order: `settings.local.toml` next to it (git-ignored), a
`.env` found walking up from the package (repo root or `~/.env`), and
environment variables `AF_<TABLE>__<KEY>`. `Job` and `Step` take their
field defaults from there, and the CLIs pass on only the flags given, so no
default is repeated in Python.

## Steps

Lives in `agentic_factory/step/`. A step is one call to a model that is not
a coder: no session, no tools. Two kinds: the llm step (next section) and
the judge step (the one after). An earlier llm step (over the OpenCode Go
API) was deleted with the summary repair, the LLM report and the LLM
extraction that used it: a job's report and output come from the coder
itself (see "How a job hands back its result"). The llm step came back in
Oct 2026 for a different reason: single calls on the coders' subscriptions,
as the building block of workflows that ask a model once and of a harness
of one's own. `scripts/run_job.py`
behind `just job` runs a job from the CLI; it takes `--json`, which swaps
the human log on stderr for `JsonLinesCallback`: one JSON object per event
on stdout, no prefix, for a log shipper or `jq`.

Small results live in Temporal history. Large deliverables live in an
artifact store keyed by run / job / try, referenced by path. The
store exists so a run can be re-executed from step N reusing earlier
results, and for human review. It is a store of outputs, not of
process state. No task.json, no attempts log, no signal files.

## Llm step

Lives in `agentic_factory/step/llm/`: one prompt to a model, text or a JSON
object back. No tools, no session, no turn loop. The coder CLIs are only
the way to their subscriptions: `claude -p` for the Claude subscription,
`opencode run` for OpenCode Go. Calling the Anthropic API with the
subscription's OAuth token and Claude Code's headers was rejected (it
breaks the terms of the subscription); the headless CLIs are the sanctioned
route, verified on claude 2.1.293 and opencode 2.0.22.

- `LlmCall` — provider (default `[step.llm].provider`), prompt,
  system_prompt (empty = the step's default from settings), model (empty =
  the provider's default under `[step.llm.<provider>]`), output_schema (a
  JSON schema, an object), workdir (empty = `[step.llm].workdir`, an empty
  folder so no CLAUDE.md or AGENTS.md leaks into the call), timeout_sec.
  `LlmCall.for_output(Model, ...)` takes the schema from a pydantic model.
- `LlmResult` — text, output (the object when a schema was given), model,
  tokens, cost_usd, duration_sec. `.parsed(Model)` is the output as the
  pydantic model, or `BadOutput`.
- `claude.py`: `claude -p <prompt> --tools "" --max-turns 1 (2 with a
  schema) --strict-mcp-config --output-format json --model <m>
  --system-prompt <ours> [--json-schema <schema>]`. `--tools ""` is what
  makes it one request: with nothing to call the model answers and stops;
  `--max-turns` alone only cuts a loop short. `--system-prompt` replaces
  Claude Code's own prompt (about 35k tokens) with ours: a call then carries
  about 3.3k tokens of context. `--strict-mcp-config` keeps the user's MCP
  servers out. `--json-schema` makes claude emit the object as
  `structured_output`, which takes it a second turn. `--bare` is not used:
  it skips the subscription login. The one JSON object claude prints
  (result, structured_output, usage, total_cost_usd, is_error) is the
  reply; `is_error` is a `ProviderError`, a schema with no object a
  `BadOutput`.
- `opencode.py`: opencode has no flag to drop tools or set the system
  prompt, so an agent with every tool off and our prompt is defined per run
  in `OPENCODE_CONFIG_CONTENT` (merged into the user's config for that
  process only) and named with `--agent`. No structured-output flag either:
  the schema goes into the prompt and the text is parsed (a code fence
  forgiven) and checked with jsonschema; a mismatch is a `BadOutput`. The
  last `step_finish` line is dropped at exit (the job harness's known
  quirk), so when the stream carried no totals they are read back from
  `session.message.list` fenced to the call's start, as the job engine does.
- `process.run_once(argv, workdir, timeout_sec, extra_env)` runs one CLI to
  its end: `TimedOut` past the limit (the process group killed),
  `ProviderError` on a non-zero exit with the output's tail, `CoderNotFound`.
- `engine.run(call, callback, client)` fills the default model, makes the
  workdir, emits one AI event (the object as JSON, or the text; usage, cost)
  and a FINISHED event, then returns the result. `catalog.llm_for(provider)`
  picks the client.
- Measured: claude/sonnet answers a one-word question in about 5 s with
  3.3k cache-write tokens for about 1.3 cents; opencode/muse in about 2.5 s
  for 0.005 cents. Both round-trip a pydantic schema.
- Runner: `llm/activity.py` is the activity, `llm/workflow.py::run_llm`
  calls it with the call's timeout plus `[llm_activity]` margin and the
  table's retry policy, the prompt's start as the UI summary. `af llm
  "<prompt>" [--provider] [--model] [--system] [--schema file] [--json]`
  runs one call right here, no Temporal: the answer on stdout, the bill on
  stderr.

## Judge step

Lives in `agentic_factory/step/judge/`: the second kind of step. The judge
step takes a **state** (text or JSON) and named **questions** and
gets **answers with probabilities** back. No prompt, no schema, no tools.
Used where a workflow branches on a judgment: rank papers by relevance,
accept or reject a draft, route a ticket. The TypeSafe jev model answers
in well under a second and bills input tokens only; the client's price
per million lives in settings so the result carries `cost_usd`.

- Questions: `Choice(question, options: name -> meaning, focus)`,
  `Score(question, levels lowest first, focus)`, `Check(question, yes, no,
  focus)`. `focus` is what the judge should attend to in the state.
- `Judgment` — provider (default typesafe), state, questions (at least
  one), model (empty = client default), timeout_sec (settings).
- `JudgmentResult` — answers by name, model, tokens, cost_usd,
  duration_sec. `.choice(name)`, `.score(name)`, `.check(name)` return the
  typed answer or raise `BadOutput` when the name or kind does not match.
- Answers: `ChoiceAnswer(choice, confidence, probabilities)`,
  `ScoreAnswer(score, confidence, probabilities, legend)` keyed by level
  index, `CheckAnswer(yes)` the probability of yes.
- `JudgeClient` is the client base (`client.py`), `catalog.py` picks one
  by provider name, `typesafe.py` is the only client so far; failures map
  to the same `JobFailed` family as the job engine (`RateLimited` carries the
  retry-after, `TimedOut`, `NetworkError`, `ProviderError`).
- `engine.run(judgment, callback, client)` emits one AI event (the answers
  as JSON, usage, cost) and a FINISHED event, then returns the result.
- Runner: `judge/activity.py` is the activity,
  `judge/workflow.py::run_judgment` calls it with the judgment's
  timeout plus `[judge_activity]` margin and the table's retry policy.
  `just judge` in the app runs one from the CLI.

## Decisions so far

- Runs on the user's laptop / server. Temporal is the `temporal` CLI dev
  server, not docker: one binary, history in a SQLite file under
  `~/.local/share/agentic_factory/`, web UI on :8233. `just temporal-install`,
  `just temporal`, `just temporal-health`; `just temporal-tailscale` also opens the UI
  to other tailnet devices at the machine's Tailscale IP. Clients use `127.0.0.1:7233`, never
  `localhost`: on macOS that resolves to IPv6 first and the server is IPv4
  only, so gRPC hangs. Postgres, for the store, runs from the repo's
  docker compose (`just db`); the runner keeps running on the host either
  way, since it needs the coder CLIs, their auth stores and the worktrees.
- The UI knows the job. `job/search_attributes.py` names six Keyword
  attributes the server indexes: `Provider`, `Model`, `Workdir` set by the
  cli when it starts the workflow, `Runner` upserted by the workflow after
  the job activity (the identity of the runner that ran its last try, from
  the activity's `TryResult` or the `ActivityError`), `Outcome` (`done` |
  `failed`) and `Verdict` upserted at the end. The UI lists them as
  columns and takes them in filters (`Provider="claude" AND Outcome="failed"`).
  They must exist on the server first: `just temporal-attributes` (the cli's
  `attributes` command) adds the missing ones once; a start with an unknown
  attribute is refused, an upsert of one blocks the workflow task. The
  runner polls as `host:pid:sha` (`identity.py`), which the task queue's
  workers page and every `ActivityTaskStarted` event show.
- Harness calls preferred over API calls for cost; both are activities.
- Beads is an input source (watcher) and an output target (a workflow
  updates status), not the internal state store. af owns its beads
  database at `~/.agentic_factory/beads` and calls `bd` directly.
- One watcher at most (beads), a Temporal Schedule of one-tick runs; a
  second schedule, the cleaner, deletes old runs by per-type rules. X monitoring is a schedule whose first
  activity runs `x watch check`.
- No YAML workflow language. Graphs are Python; a data-driven DAG
  interpreter can be added later if needed.
- Langfuse from milestone one, since the stream parser is needed anyway.

## First milestone

One job, started manually from the CLI on Temporal, returning
a `JobResult` with a report, with retries classified by cause. Everything
else layers on top.
