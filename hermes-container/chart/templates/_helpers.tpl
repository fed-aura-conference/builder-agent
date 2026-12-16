
{{/*
Env block shared by every container that runs the agent-skills push script
(agent, Studio sidecar, sync sidecar). Token comes from the Secret.
*/}}
{{- define "builderAgent.agentSkillsEnv" -}}
{{- if .Values.agentSkills.enabled }}
- name: AGENT_SKILLS_REPO
  value: {{ .Values.agentSkills.repo | quote }}
- name: AGENT_SKILLS_BRANCH
  value: {{ .Values.agentSkills.branch | quote }}
- name: AGENT_SKILLS_GIT_NAME
  value: {{ .Values.agentSkills.gitName | quote }}
- name: AGENT_SKILLS_GIT_EMAIL
  value: {{ .Values.agentSkills.gitEmail | quote }}
- name: AGENT_SKILLS_GIT_TOKEN
  valueFrom:
    secretKeyRef:
      name: {{ .Values.agent.name }}-agent-skills-git
      key: AGENT_SKILLS_GIT_TOKEN
{{- end }}
{{- end }}

{{/*
Env block for the MLflow trace exporter, shared by every container that runs
hermes sessions (agent + Studio sidecar), since hooks fire wherever the session
runs. No credential here: the exporter reads the pod's own projected
ServiceAccount token from disk on every call, because the kubelet rotates it.
*/}}
{{- define "builderAgent.mlflowTraceEnv" -}}
{{- if .Values.mlflowTracing.enabled }}
- name: MLFLOW_TRACE_TRACKING_URI
  value: {{ .Values.mlflowTracing.trackingUri | quote }}
- name: MLFLOW_TRACE_ENDPOINT
  value: {{ .Values.mlflowTracing.otlpEndpoint | quote }}
- name: MLFLOW_TRACE_WORKSPACE
  value: {{ .Values.mlflowTracing.workspace | quote }}
- name: MLFLOW_TRACE_EXPERIMENT
  value: {{ .Values.mlflowTracing.experiment | quote }}
- name: MLFLOW_TRACE_SERVICE_NAME
  value: {{ .Values.mlflowTracing.serviceName | quote }}
- name: MLFLOW_TRACE_ENVIRONMENT
  value: {{ .Values.mlflowTracing.environment | quote }}
- name: MLFLOW_TRACE_MAX_CHARS
  value: {{ .Values.mlflowTracing.maxChars | quote }}
- name: MLFLOW_TRACE_HTTP_TIMEOUT
  value: {{ .Values.mlflowTracing.httpTimeout | quote }}
{{- end }}
{{- end }}
