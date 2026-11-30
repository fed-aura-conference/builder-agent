# Mattermost on OpenShift

Helm chart for deploying [Mattermost](https://mattermost.com) Team Edition on OpenShift using the [Mattermost Operator](https://github.com/mattermost/mattermost-operator).

## Architecture

```
Mattermost Operator (cluster-scoped, installed separately)
        |
        v watches
Mattermost CR  ──────────────────> Deployment + Service:8065
        ^                                       |
        |                                       v
DB Connection Secret ──> PostgreSQL    OpenShift Route ──> users
```

The chart creates a bundled PostgreSQL instance, database connection secrets, SCC bindings, an OpenShift Route, and a `Mattermost` custom resource. The pre-installed Mattermost Operator reconciles the CR into a running Mattermost deployment.

## Prerequisites

- OpenShift 4.12+
- Cluster-admin access (required for SCC bindings)
- Helm 3.x
- Mattermost Operator installed (see below)

### Install the Mattermost Operator

```bash
helm repo add mattermost https://helm.mattermost.com
helm repo update

helm install mattermost-operator mattermost/mattermost-operator \
  -n mattermost-operator --create-namespace
```

Verify the operator is running:

```bash
oc get pods -n mattermost-operator
```

## Quick Start

```bash
oc new-project mattermost

helm install mattermost ./mattermost-ocp -n mattermost
```

Get the Mattermost URL:

```bash
oc get route mattermost -n mattermost -o jsonpath='{.spec.host}'
```

Open that URL in a browser to complete the initial admin setup.

## Configuration

| Parameter | Description | Default |
|---|---|---|
| `mattermost.name` | CR and service name | `mattermost` |
| `mattermost.image` | Container image | `mattermost/mattermost-team-edition` |
| `mattermost.version` | Image tag | `11.8.4` |
| `mattermost.size` | Sizing preset (100users - 25000users) | `1000users` |
| `mattermost.replicas` | Pod replicas (1 for Team Edition) | `1` |
| `mattermost.siteUrl` | Site URL (auto-derived from Route if empty) | `""` |
| `mattermost.mattermostEnv` | Extra environment variables | `[]` |
| `mattermost.licenseSecret` | Enterprise license secret name | `""` |
| `postgresql.enabled` | Deploy bundled PostgreSQL | `true` |
| `postgresql.image.repository` | PostgreSQL image | `postgres` |
| `postgresql.image.tag` | PostgreSQL version | `15` |
| `postgresql.auth.database` | Database name | `mattermost` |
| `postgresql.auth.username` | Database user | `mattermost` |
| `postgresql.auth.password` | Database password (auto-generated if empty) | `""` |
| `postgresql.persistence.size` | PVC size for database | `10Gi` |
| `postgresql.persistence.storageClass` | StorageClass (cluster default if empty) | `""` |
| `externalDatabase.secret` | Pre-existing DB secret (when `postgresql.enabled=false`) | `""` |
| `fileStore.type` | Storage type: `local` or `s3` | `local` |
| `fileStore.local.storageSize` | PVC size for local file storage | `50Gi` |
| `fileStore.s3.url` | S3/MinIO endpoint URL | `""` |
| `fileStore.s3.bucket` | S3 bucket name | `""` |
| `fileStore.s3.accessKey` | S3 access key | `""` |
| `fileStore.s3.secretKey` | S3 secret key | `""` |
| `fileStore.s3.existingSecret` | Pre-existing S3 credentials secret | `""` |
| `route.enabled` | Create OpenShift Route | `true` |
| `route.host` | Route hostname (auto-generated if empty) | `""` |
| `route.tls.termination` | TLS termination type | `edge` |
| `scc.enabled` | Create anyuid SCC RoleBindings | `true` |

## Using an External Database

Disable the bundled PostgreSQL and provide a pre-existing secret:

```bash
helm install mattermost ./mattermost-ocp -n mattermost \
  --set postgresql.enabled=false \
  --set externalDatabase.secret=my-db-secret
```

The secret must contain these keys:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: my-db-secret
type: Opaque
stringData:
  DB_CONNECTION_STRING: "postgres://user:pass@host:5432/mattermost?sslmode=disable&connect_timeout=10"
  DB_CONNECTION_CHECK_URL: "postgres://user:pass@host:5432/mattermost?sslmode=disable"
  MM_SQLSETTINGS_DATASOURCEREPLICAS: "postgres://user:pass@host:5432/mattermost?sslmode=disable&connect_timeout=10"
```

## Using S3 File Storage

```bash
helm install mattermost ./mattermost-ocp -n mattermost \
  --set fileStore.type=s3 \
  --set fileStore.s3.url=s3.amazonaws.com \
  --set fileStore.s3.bucket=my-bucket \
  --set fileStore.s3.accessKey=AKIAIOSFODNN7EXAMPLE \
  --set fileStore.s3.secretKey=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY
```

## Upgrading

If you did not pin `postgresql.auth.password`, retrieve it first:

```bash
export PG_PASSWORD=$(oc get secret <release>-mattermost-ocp-postgresql -n mattermost \
  -o jsonpath='{.data.postgresql-password}' | base64 -d)

helm upgrade mattermost ./mattermost-ocp -n mattermost \
  --set postgresql.auth.password=$PG_PASSWORD
```

## Uninstalling

```bash
helm uninstall mattermost -n mattermost
oc delete pvc -l app.kubernetes.io/instance=mattermost -n mattermost
```

## License

Apache License 2.0
