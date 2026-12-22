set positional-arguments

# agentic_factory — monorepo commands. Run `just` to list them.
# Each package has its own justfile; these recipes fan out to them.

packages := "common/factory_settings common/factory_store app/agentic_factory app/distill app/research app/tutorial app/article app/decision_tree app/autocode runners/temporal_agentic_factory"

# default: show available recipes
default:
    @just --list

# install / sync every workspace member into one .venv
sync:
    uv sync --all-packages

# lint + format check + types + tests for every package
check:
    for p in {{packages}}; do just --justfile $p/justfile --working-directory $p check || exit 1; done

# tests for every package
test *ARGS:
    for p in {{packages}}; do just --justfile $p/justfile --working-directory $p test {{ARGS}} || exit 1; done

# format every package
fmt:
    for p in {{packages}}; do just --justfile $p/justfile --working-directory $p fmt || exit 1; done

# install the `temporal` CLI
temporal-install:
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory temporal-install

# start the local Temporal dev server (gRPC 127.0.0.1:7233, UI :8233, history in a SQLite file)
temporal:
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory temporal

# start Temporal + N runners + coders at every login (macOS LaunchAgents), remove them, or show their state
autostart-install N="2":
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory autostart-install {{N}}

autostart-uninstall:
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory autostart-uninstall

autostart-status:
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory autostart-status

# the dev server with its UI shared on the tailnet
temporal-tailscale:
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory temporal-tailscale

# is the dev server up?
temporal-health:
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory temporal-health

# start the Temporal runner (polls task queues), after (re)creating the cleaner schedule (beads poll disabled)
runner *ARGS:
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory runner "$@"

# start N runner processes in the background on this machine (default 2), logs under ~/.local/share/agentic_factory/runner-logs; then the cleaner schedule (beads poll disabled)
runners N="2":
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory runners {{N}}

# stop every runner process on this machine, each by its exact pid
runners-stop:
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory runners-stop

# start the one coders process in the background (per-provider coder limits), log under ~/.local/share/agentic_factory/runner-logs
coders:
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory coders

# stop the coders process by its exact pid, letting running coder jobs finish first
coders-stop:
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory coders-stop

# Start one job on Temporal and wait for it (`af run job`; needs `just temporal`, `just runner` and `just coders`): just run "prompt" --model ...
run *ARGS:
    just --justfile runners/temporal_agentic_factory/justfile --working-directory runners/temporal_agentic_factory run "$@"

# Run one llm job directly (no Temporal) and watch its events: just job "prompt" --model ...
job *ARGS:
    just --justfile app/agentic_factory/justfile --working-directory app/agentic_factory run "$@"

# start Postgres (docker compose, 127.0.0.1:5432, user/password/db "factory") and apply the migrations
db:
    docker compose up -d --wait postgres
    just db-migrate

# stop Postgres; the data stays in its volume
db-stop:
    docker compose stop postgres

# apply every migration to the database (AF_STORE__URL overrides the shared default)
db-migrate:
    just --justfile common/factory_store/justfile --working-directory common/factory_store migrate
