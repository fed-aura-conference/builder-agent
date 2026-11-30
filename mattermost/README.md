# Mattermost

Deployment assets for the Mattermost instance running on **cai-prod**, in the
`mattermost` namespace.

The chart in `mattermost-ocp/` was recovered from the live Helm release and
verified to render byte-for-byte identical to what is deployed — see
[Provenance](#provenance).

## Live state (cai-prod, as of 2026-11-30)

| | |
|---|---|
| URL | https://mattermost-mattermost.apps.caiprod.rhoai.rh-aiservices-bu.com |
| Namespace | `mattermost` |
| Helm release | `mattermost`, chart `mattermost-ocp-0.1.0`, installed 2026-07-29 |
| Mattermost | Team Edition 11.8.4 (`mattermost/mattermost-team-edition`) |
| Operator | `mattermost-operator-1.0.5` (app 1.25.4) in namespace `mattermost-operator` |
| Database | bundled PostgreSQL 15, single-replica StatefulSet |
| Storage | `mattermost-data` 50Gi RWO (uploads), `data-...-postgresql-0` 10Gi RWO (database), both `gp3-csi` |

Installed entirely with chart defaults — the release carries no user-supplied
values.

## Architecture

```
Mattermost Operator (namespace mattermost-operator, watches all namespaces)
        |
        | reconciles
        v
Mattermost CR ──────────────> Deployment "mattermost" + Service :8065
        |                                      ^
        | database.external.secret             |
        v                                      |
mattermost-mattermost-ocp-db-connection        |
        |                                      |
        v                                      |
PostgreSQL StatefulSet + Service :5432    OpenShift Route (edge TLS) ──> users
```

The chart itself creates only the `Mattermost` CR, the PostgreSQL StatefulSet /
Service / ServiceAccount / Secrets, the uploads PVC, the anyuid RoleBindings and
the Route. The Deployment, ReplicaSet and the `mattermost` Service are created
by the **operator** from the CR — they are not in this chart, so don't expect to
find or edit them here.

`ingress.enabled: false` in the CR means the operator creates no Ingress; the
Route is the only ingress path. That is also why `oc get mattermost` reports
`ENDPOINT: not available` — expected, not a fault.

## Deploying

Needs cluster-admin: the chart creates SCC RoleBindings, and the operator is
cluster-scoped.

### 1. Operator (once per cluster)

Already present on cai-prod — skip unless you are building a new cluster.

```bash
helm repo add mattermost https://helm.mattermost.com
helm repo update

helm install mattermost-operator mattermost/mattermost-operator \
  --version 1.0.5 \
  -n mattermost-operator --create-namespace

oc get pods -n mattermost-operator
```

### 2. Mattermost

```bash
oc new-project mattermost   # or: oc project mattermost

helm install mattermost ./mattermost-ocp -n mattermost
```

Watch it settle — the operator takes a minute to create the Deployment:

```bash
oc get mattermost mattermost -n mattermost -w   # wait for STATE=stable
oc get route mattermost -n mattermost -o jsonpath='{.spec.host}{"\n"}'
```

Then open the URL and complete the first-run admin setup in the browser.

### Upgrading an existing install

```bash
helm upgrade mattermost ./mattermost-ocp -n mattermost
```

## Gotchas

**Pin the database password before any reinstall.** With
`postgresql.auth.password` empty, the chart generates a 24-character password on
first install. On *upgrade* it reuses the existing one via a `lookup` of the
Secret, so upgrades are safe. But a `helm uninstall` + `helm install` against a
retained PVC generates a *new* password while the database still holds the old
one, and Mattermost will fail to connect. Capture it first:

```bash
oc get secret mattermost-mattermost-ocp-postgresql -n mattermost \
  -o jsonpath='{.data.postgresql-password}' | base64 -d
```

and pass it as `--set postgresql.auth.password=<value>`.

**The operator mutates the CR.** `mattermost.resources` is empty here, so the
operator fills in `scheduling.resources` itself (currently 500m/500Mi requests,
4 CPU/8Gi limits). `oc get mattermost -o yaml` will therefore not match
`helm get manifest`. Set `mattermost.resources` if you want those pinned.

**Both pods need the anyuid SCC**, and both currently run under it. The
Mattermost pod pins `runAsUser: 2000` / `fsGroup: 2000` (from
`mattermost.podSecurityContext`), which the restricted SCC forbids because it
assigns a random UID from the namespace range instead. The PostgreSQL pod sets
no `runAsUser` at all, so the official `postgres` image starts as root and drops
to the `postgres` user through its own entrypoint — also something restricted
rejects. `scc.enabled: true` grants both. Setting it to `false` without first
reworking the security contexts will leave both pods failing to start.

**Storage is RWO.** Uploads live on a single ReadWriteOnce PVC mounted by the
Mattermost pod, which caps you at one replica on one node. Team Edition does not
cluster anyway; switch `fileStore.type` to `s3` before scaling out.

**`mattermost-ocp/README.md` has one stale line:** it documents
`mattermost.size` as defaulting to `1000users`. The actual default in
`values.yaml` is `''` (empty), which omits `size` from the CR entirely. Empty is
what cai-prod runs.

## Provenance

This folder was reconstructed from the running cluster, not from an upstream
source — `mattermost-ocp` is a local chart with no published repository.

Everything under `mattermost-ocp/templates/`, plus `.helmignore` and
`mattermost-ocp/README.md`, is byte-for-byte as stored in the release secret
`sh.helm.release.v1.mattermost.v1`.

`Chart.yaml` and `values.yaml` are reformatted: Helm stores parsed values, so the
original key order and comments were unrecoverable. The keys and values are
unchanged and comments were added from reading the templates. Verified with:

```bash
helm template mattermost ./mattermost-ocp -n mattermost \
  --set postgresql.auth.password="$(oc get secret mattermost-mattermost-ocp-postgresql \
    -n mattermost -o jsonpath='{.data.postgresql-password}' | base64 -d)" \
  | diff - <(helm get manifest mattermost -n mattermost)
```

The only reported difference is a single trailing blank line, which `helm get
manifest` adds and `helm template` does not.

### Install-verified

Installed from this folder onto a clean OpenShift 5.0.1 cluster
(`ocp.p6gfm.sandbox2308`, no operator, no namespaces) on 2026-11-30, following
the steps in [Deploying](#deploying) verbatim. Result: operator ready, CR
`stable` in under a minute, both pods `Running` under the `anyuid` SCC, both
PVCs bound on `gp3-csi`, and `GET /api/v4/system/ping` returning
`{"status":"OK"}` through the Route.

Diffing that install's manifest against cai-prod's:

```bash
diff <(helm get manifest mattermost -n mattermost --kube-context <sandbox>) \
     <(helm get manifest mattermost -n mattermost --kube-context <cai-prod>)
```

4 differing lines out of 291 — the generated PostgreSQL password and the three
connection strings derived from it. Every other resource is identical.
