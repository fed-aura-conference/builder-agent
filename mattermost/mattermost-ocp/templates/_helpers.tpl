{{/*
Chart name truncated to 63 chars.
*/}}
{{- define "mattermost-ocp.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Fully qualified app name. Uses release name, truncated to 63 chars.
*/}}
{{- define "mattermost-ocp.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Chart label value.
*/}}
{{- define "mattermost-ocp.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels.
*/}}
{{- define "mattermost-ocp.labels" -}}
helm.sh/chart: {{ include "mattermost-ocp.chart" . }}
{{ include "mattermost-ocp.selectorLabels" . }}
app.kubernetes.io/version: {{ .Values.mattermost.version | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels.
*/}}
{{- define "mattermost-ocp.selectorLabels" -}}
app.kubernetes.io/name: {{ include "mattermost-ocp.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
PostgreSQL fullname.
*/}}
{{- define "mattermost-ocp.postgresql.fullname" -}}
{{- printf "%s-postgresql" (include "mattermost-ocp.fullname" .) | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
PostgreSQL labels.
*/}}
{{- define "mattermost-ocp.postgresql.labels" -}}
{{ include "mattermost-ocp.labels" . }}
app.kubernetes.io/component: database
{{- end }}

{{/*
PostgreSQL selector labels.
*/}}
{{- define "mattermost-ocp.postgresql.selectorLabels" -}}
{{ include "mattermost-ocp.selectorLabels" . }}
app.kubernetes.io/component: database
{{- end }}

{{/*
Mattermost CR name.
*/}}
{{- define "mattermost-ocp.mattermost.name" -}}
{{- .Values.mattermost.name | default (include "mattermost-ocp.fullname" .) }}
{{- end }}

{{/*
Database connection secret name.
*/}}
{{- define "mattermost-ocp.db-secret.name" -}}
{{- printf "%s-db-connection" (include "mattermost-ocp.fullname" .) | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
S3 file store secret name.
*/}}
{{- define "mattermost-ocp.s3-secret.name" -}}
{{- printf "%s-s3-credentials" (include "mattermost-ocp.fullname" .) | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
PostgreSQL password: use explicit value, lookup existing secret, or generate.
Uses lookup to preserve the password across helm upgrades.
*/}}
{{- define "mattermost-ocp.postgresql.password" -}}
{{- if .Values.postgresql.auth.password -}}
{{- .Values.postgresql.auth.password -}}
{{- else -}}
{{- $existing := lookup "v1" "Secret" .Release.Namespace (include "mattermost-ocp.postgresql.fullname" .) -}}
{{- if $existing -}}
{{- index $existing.data "postgresql-password" | b64dec -}}
{{- else -}}
{{- randAlphaNum 24 -}}
{{- end -}}
{{- end -}}
{{- end }}
