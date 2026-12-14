# Test cluster

3-node dqlite cluster used by the integration tests of the four
sibling Python packages (`python-dqlite-wire`, `python-dqlite-client`,
`python-dqlite-dbapi`, `sqlalchemy-dqlite`).

## Quick start

```bash
docker compose up -d
(cd .. && PYTHONPATH=testlib uv run python -m dqlitetestlib.ready localhost:9001 localhost:9002 localhost:9003)
```

The second command returns once the cluster has a leader and all three
nodes are voters. `scripts/run-tests.sh` does both steps itself.

Stop and reset:

```bash
docker compose down -v   # -v wipes the per-node data volumes
```

## Cluster shape

| Service | Bind / advertised address | Role      |
|---------|---------------------------|-----------|
| node1   | 127.0.0.1:9001            | Bootstrap |
| node2   | 127.0.0.1:9002            | Voter     |
| node3   | 127.0.0.1:9003            | Voter     |

The three nodes share one network namespace, the one of the `net`
container, and each listens on its own loopback port there. `net`
publishes those ports on the host's loopback, so a test runner on the
host reaches every node at the address the node advertises
(`127.0.0.1:9001` etc.). No host networking is involved, so this works
wherever Docker can publish a port, Docker Desktop on macOS and
Windows included.

`net` also forwards the published ports to the nodes (`socat`) and
carries `iptables`, with which tests partition the nodes inside that
namespace; see "Partitions" in `testlib/README.md`.

Ports 9001-9003 are dqlite's canonical defaults and match the
sibling packages' integration-test defaults (`DQLITE_TEST_CLUSTER`
defaults to `localhost:9001`), so no env-var overrides are needed
for the standard run.

## The image

The compose file pins `letsdiscodev/dqlite:0.1.0-patched-null`. That
image is built from this directory's `Dockerfile`, which:

1. Clones `canonical/dqlite` at v1.18.5,
2. Applies `patches/0001-preserve-sqlite-null-type-for-null-values.patch`
   (the local fix for canonical/dqlite#882 — without it, NULL cells
   in `BOOLEAN` / `DATETIME` columns are indistinguishable from
   `False` / `""` on the wire),
3. Builds the dqlite + raft + go-dqlite-demo binaries,
4. Drops them into a slim runtime image alongside the
   `scripts/init-node.sh` and `scripts/healthcheck.sh` entry-points.

To rebuild from source instead of pulling:

```bash
docker compose build
docker compose up -d
```

When canonical/dqlite#882 lands upstream and a release ships, bump
the `DQLITE_VERSION` build-arg in the `Dockerfile` and drop the
patch.

## Health checks

Each node has a shallow TCP-listen healthcheck so compose's
`depends_on: condition: service_healthy` correctly sequences the
follower nodes behind the bootstrap node:

```bash
docker compose ps
```

Healthy means "TCP port is listening". For "node has joined the
cluster and is serving Raft writes", connect a client and call
`ClusterClient.find_leader()`, or run `python -m dqlitetestlib.ready`
as in the quick start, which also waits for every node to be a voter.

## Environment variables

The Python packages' integration tests honour two environment
variables for cluster discovery:

| Variable                      | Default                                              | What it controls                                                  |
|-------------------------------|------------------------------------------------------|-------------------------------------------------------------------|
| `DQLITE_TEST_CLUSTER`         | `localhost:9001`                                     | Single-node bootstrap address (some tests want exactly one entry) |
| `DQLITE_TEST_CLUSTER_NODES`   | `localhost:9001,localhost:9002,localhost:9003`       | Full node list (most fixtures use this)                           |

These defaults match the cluster's bind addresses, so simply running
the test runner (or pytest directly) with the cluster up is enough —
no exports needed.

## Files

- `Dockerfile` — multi-stage image build (canonical/dqlite + patch).
- `docker-compose.yml` — 3-node cluster definition.
- `net/` — image of the `net` container: the port forwarder and
  `iptables`.
- `patches/` — local patches applied to the upstream dqlite source.
- `scripts/init-node.sh` — per-node entrypoint baked into the image.
- `scripts/healthcheck.sh` — container healthcheck baked into the image.

## Updating the pinned versions

The image is built from three upstream projects, each pinned in
`Dockerfile` so that a rebuild gives the same server:

| What | Pinned by | Upstream |
|------|-----------|----------|
| dqlite | `DQLITE_VERSION` (a release tag) | https://github.com/canonical/dqlite |
| raft | `RAFT_REF` (a commit) | https://github.com/canonical/raft (archived, no longer changes) |
| go-dqlite, for the `dqlite-demo` server | `GO_DQLITE_REF` (a commit) | https://github.com/canonical/go-dqlite |

Nothing updates these by itself. Look at them when a new dqlite
release comes out, when the Python packages need a server feature or
fix, and otherwise a few times a year. To update:

1. Pick the new versions. For dqlite, a release tag. For go-dqlite, a
   commit that builds with the Go version of the builder stage:

   ```bash
   git ls-remote https://github.com/canonical/go-dqlite.git HEAD
   ```

   A newer go-dqlite may need a newer `golang:` base image, and a newer
   dqlite may need the `raft` build removed or changed.
2. Edit the `ARG` lines in `Dockerfile`. If dqlite changed, check that
   the patches in `patches/` still apply, and drop those that were
   merged upstream.
3. Give the image a new tag: change `image:` in `docker-compose.yml`
   (every occurrence).
4. Build it and run everything against it:

   ```bash
   docker compose build
   docker compose down -v
   ../scripts/run-tests.sh --strict --netfault
   ```

5. Push the image, so that CI and other machines pull it and do not
   have to build it:

   ```bash
   docker push letsdiscodev/dqlite:<new tag>
   ```

## Architecture notes

- **One network namespace, loopback advertisement**: dqlite
  advertises the address it binds to, and that address has to work
  both between the nodes and from the host. Sharing one namespace and
  publishing its ports on the host's loopback makes `127.0.0.1:9001`
  etc. true on both sides. An earlier bridge-mode setup advertised
  `0.0.0.0:9001`, which clients correctly reject as the unspecified
  IP literal.
- **Distinct ports per node**: required because the nodes share one
  loopback. node1=9001, node2=9002, node3=9003, the canonical dqlite
  range; 9004 is the spare node's.
- **Forwarded client connections**: a published port arrives on the
  `net` container's own interface, while the nodes listen on its
  loopback only, so `net/forward.sh` forwards each port. It connects
  from `127.0.0.2`, which lets a partition rule tell the tests'
  connections from the nodes' own (`127.0.0.1`).
- **Auto-generated Raft node ids**: the `dqlite-demo` binary
  generates node ids on first boot; they are NOT the `NODE_ID`
  env var (which the in-repo `init-node.sh` only uses for the data
  subdirectory). Tests that need to address a node by id should
  read the live id from `ClusterClient.cluster_info()`.
