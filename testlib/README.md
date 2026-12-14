# testlib

Shared test utilities for the four sibling packages
(`python-dqlite-wire`, `python-dqlite-client`, `python-dqlite-dbapi`,
`sqlalchemy-dqlite`). The testlib provides:

- `TestClusterControl` — drives the test cluster deterministically
  (transfer leadership, observe convergence) using
  `ClusterClient.transfer_leadership` from `python-dqlite-client`.
- A `cluster_control` pytest fixture wrapping the above against the
  env-configured cluster.
- `FaultProxy` and the `fault_proxy` fixture — make one client's
  replies go wrong, in process (see "Faults" below).
- `NetfaultCluster` and the `netfault_cluster` fixture — a second
  cluster whose nodes can be partitioned (opt-in, see "Faults" below).

Not pip-installable — `python-dqlite-dev` is a development-only repo.
Consumer packages reach the testlib by adding it to `sys.path` from
their own `tests/conftest.py`.

## Bootstrap snippet for consumer packages

In each consumer's `tests/conftest.py`:

```python
import sys
from pathlib import Path

# Add python-dqlite-dev's testlib to sys.path so tests can import
# from ``dqlitetestlib``. Sibling-repo path: tests are at
# <pkg>/tests/conftest.py; python-dqlite-dev is at <workspace>/python-dqlite-dev.
_TESTLIB = (
    Path(__file__).resolve().parent.parent.parent
    / "python-dqlite-dev"
    / "testlib"
)
if _TESTLIB.exists() and str(_TESTLIB) not in sys.path:
    sys.path.insert(0, str(_TESTLIB))

# Re-export the cluster_control fixture so tests can request it by
# name without an explicit import.
pytest_plugins = ["dqlitetestlib.fixtures"]
```

Tests then write:

```python
from dqlitetestlib import TestClusterControl

async def test_pool_recovers_after_leader_flip(
    cluster_control: TestClusterControl,
) -> None:
    result = await cluster_control.force_leader_flip()
    assert result.leader_after == result.target.address
    # ... assert the pool re-routes to the new leader ...
```

## Faults

### Replies that go wrong: `FaultProxy`

Pass `fault_proxy.dial` as `dial_func` to a `DqliteConnection`, a
pool or a DB-API connection. Every connection it opens then runs
through a loopback relay inside the test process. Requests are always
forwarded, so the server executes them; set what happens to the
replies before sending the request under test:

```python
async def test_reply_lost(fault_proxy: FaultProxy) -> None:
    conn = DqliteConnection(leader, timeout=1.5, dial_func=fault_proxy.dial)
    await conn.connect()
    fault_proxy.drop_replies = True  # the client's read times out
    ...
```

| Setting | What the client sees |
|---|---|
| `drop_replies = True` | nothing, until its read timeout |
| `reset_on_next_reply()` | a connection reset |
| `truncate_next_reply(n)` | the first `n` bytes, then end of stream |
| `fail_next_reply(code, message)` | a failure response in place of the real reply |

It needs no privileges and no cluster changes, so these tests run in
the default suite and cannot disturb other tests.

### Partitions: `NetfaultCluster`

`netfault_cluster` starts a second 3-node cluster
(`cluster/docker-compose.netfault.yml`) on a private Docker network
and removes it at the end of the session. Its one fault is
`isolate_from_followers(leader_address)`: the leader stops hearing
the other nodes while they still hear it, so a write is replicated,
the leader steps down and fails it with "leadership lost", and a
follower commits it.

The rules are iptables rules inside the nodes' own network
namespaces, set through a helper container next to each node. Nothing
is changed on the host, and the rules disappear with the containers.

Tests that request the fixture are skipped unless `DQLITE_NETFAULT=1`
(`run-tests.sh --netfault`); CI sets it. They need a Linux host,
because they reach the nodes at their bridge addresses, and each takes
10 to 25 seconds. If the default subnet `172.31.93.0/24` is taken, set
`DQLITE_NETFAULT_SUBNET` to another prefix such as `10.99.7`.

## Layout

```
testlib/
├── dqlitetestlib/
│   ├── __init__.py        # public names
│   ├── cluster_control.py # TestClusterControl
│   ├── proxy.py           # FaultProxy
│   ├── netfault.py        # NetfaultCluster
│   └── fixtures.py        # pytest fixtures
└── tests/                 # the testlib's own tests (no cluster needed)
```

`pyproject.toml` at the repo root configures ruff, mypy and pytest
for the testlib; `uv run pytest` there runs `testlib/tests`.

## What it does NOT do (yet)

- **No container kill/restart primitives.** The current
  `TestClusterControl` only flips leadership via
  `transfer_leadership` — the graceful step-down path. Tests that
  need to model a hard node failure (kill the leader, observe pool
  invalidation) need a `kill_node` / `start_node` primitive that
  shells out to docker. Coming when a test actually needs it.
- **No state snapshot/restore.** Tests that flip the leader leave
  the cluster with a different leader than they started; subsequent
  tests must tolerate that, or wrap the test body in
  `async with cluster_control.original_leader_restored():`.
