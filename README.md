# python-dqlite-dev

Development-environment glue for the four-package Python dqlite stack:

- [`python-dqlite-wire`](https://github.com/letsdiscodev/python-dqlite-wire)
  — wire-protocol codec (encode + decode every dqlite request/response type).
- [`python-dqlite-client`](https://github.com/letsdiscodev/python-dqlite-client)
  — async client (leader discovery, connection management, admin ops).
- [`python-dqlite-dbapi`](https://github.com/letsdiscodev/python-dqlite-dbapi)
  — PEP 249 (DB-API 2.0) sync + async surface.
- [`sqlalchemy-dqlite`](https://github.com/letsdiscodev/sqlalchemy-dqlite)
  — SQLAlchemy 2.0 dialect (sync `dqlite://` + async `dqlite+aio://`).

This repo contains the dev-environment pieces shared across all four:
the test cluster (Docker), the cross-package test runner, the shared
commit-message checker, and the test library that drives the cluster
(leader transfers, spare nodes) from integration tests. None of
this ships as a published package — it is a development-only repo
that contributors clone alongside the four production packages.

## Layout

```
<workspace>/                       # any directory; the four packages
│                                  # must be siblings of this repo
├── python-dqlite-dev/             # this repo
│   ├── cluster/                   # 3-node test cluster
│   │   ├── docker-compose.yml
│   │   ├── Dockerfile
│   │   ├── patches/
│   │   ├── scripts/
│   │   └── README.md
│   ├── scripts/
│   │   ├── run-tests.sh           # runs lint + tests across all 4 packages
│   │   ├── check-commit-msg.sh    # commit-message rule shared by the 4 packages
│   │   └── README.md
│   ├── testlib/                   # dqlitetestlib: cluster control, fault helpers, fixtures
│   └── pyproject.toml             # ruff, mypy and pytest settings for the testlib
├── python-dqlite-wire/
├── python-dqlite-client/
├── python-dqlite-dbapi/
└── sqlalchemy-dqlite/
```

The four production packages reference each other via
`[tool.uv.sources]` path-links (`python-dqlite-dbapi` depends on
sibling `../python-dqlite-client`, etc.), so cloning all five into a
single workspace lets `uv sync` pick up local edits without
publishing or installing.

## First-time setup

1. Install [uv](https://docs.astral.sh/uv/) and Docker.
2. Clone all five repos into one workspace directory:

   ```bash
   mkdir dqlite-workspace && cd dqlite-workspace
   for repo in python-dqlite-dev python-dqlite-wire \
               python-dqlite-client python-dqlite-dbapi \
               sqlalchemy-dqlite; do
       git clone "https://github.com/letsdiscodev/${repo}.git"
   done
   ```

3. Sync each package's dev environment:

   ```bash
   for pkg in python-dqlite-wire python-dqlite-client \
              python-dqlite-dbapi sqlalchemy-dqlite; do
       (cd "$pkg" && uv sync --extra dev)
   done
   ```

## Running the test suite

Bring up the test cluster and run all packages' tests:

```bash
cd python-dqlite-dev
./scripts/run-tests.sh
```

That will:

1. Start the 3-node cluster from `cluster/docker-compose.yml`
   (host networking on the canonical 9001-9003 dqlite ports).
2. Wait for each node to listen.
3. Run ruff + mypy + pytest against every sibling package found in
   the parent directory.
4. Run the SQLAlchemy dialect compliance suite under
   `sqlalchemy-dqlite/tests/compliance/`.
5. Report pass / fail per package and exit non-zero on any failure.

Other modes:

```bash
./scripts/run-tests.sh --unit         # unit tests only — no cluster needed
./scripts/run-tests.sh --no-cluster   # tests against an already-running cluster
./scripts/run-tests.sh --no-lint      # skip ruff + mypy
./scripts/run-tests.sh --optimize     # also run the unit suites under PYTHONOPTIMIZE=1
./scripts/run-tests.sh --strict       # a missing sibling package fails the run
```

To run a single package's tests by hand against this cluster, no
env vars are needed — the integration suites default to
`localhost:9001` (single-node) and `localhost:9001,localhost:9002,
localhost:9003` (full node list) which match the cluster's bind
addresses:

```bash
cd ../python-dqlite-client && uv run pytest tests/integration/
```

See `cluster/README.md` for cluster shape, ports, and the published
image's provenance (canonical/dqlite v1.18.5 + a local patch for
[canonical/dqlite#882](https://github.com/canonical/dqlite/issues/882)).

## CI

`.github/workflows/integration.yml` checks out this repo and the four
packages side by side on a GitHub-hosted runner and runs
`scripts/run-tests.sh --strict --netfault`: lint, type-check, unit and
integration tests against the 3-node cluster, the tests that partition
a second cluster, and the SQLAlchemy compliance suite. The packages' own CI runs unit tests only, so this
is the only place the integration suites run automatically. That
full run uses the latest SQLAlchemy 2.1. Two more legs run
`sqlalchemy-dqlite` alone on the other series it supports (its minimum
2.0.44 and the latest 2.0). The run summary lists the five commits
that were tested.

It runs:

- every night (05:23 UTC), with the four packages at `main`;
- on pull requests to this repo and on pushes to its `main`, with the
  four packages at `main`;
- by hand, with a branch, tag or SHA of your choice for each package:

  ```bash
  gh workflow run integration.yml -R letsdiscodev/python-dqlite-dev \
      -f dbapi-ref=my-branch -f client-ref=my-branch
  ```

  (or *Actions → Integration → Run workflow*). Inputs left out default
  to `main`. Add `--ref <branch>` to use a branch of this repo.

When the nightly run fails, the workflow opens an issue titled
"Nightly integration run failed" in this repo, or comments on that
issue if it is still open, with a link to the run. Close the issue
once the failure is fixed. Pull-request, push and manual runs do not
touch the issue.

**The nightly schedule stops by itself.** GitHub disables scheduled
workflows in a public repository after 60 days without repository
activity (it emails the repository admins shortly before, and the
Actions tab then shows "This scheduled workflow is disabled"). Pull
requests, pushes and manual runs still work in that state. To get
the nightly run back, press *Enable workflow* on the workflow's page
in the Actions tab, or run:

```bash
gh workflow enable integration.yml -R letsdiscodev/python-dqlite-dev
```

Any commit pushed to this repo restarts the 60-day clock.

## License

MIT (see `LICENSE`).
