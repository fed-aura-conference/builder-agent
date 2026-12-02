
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
