{{- define "vibefab.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "vibefab.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "vibefab.selectorLabels" -}}
app.kubernetes.io/name: {{ include "vibefab.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "vibefab.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{ include "vibefab.selectorLabels" . }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "vibefab.image" -}}
{{- printf "%s:%s" (required "image.repository is required: build the image yourself (charts/vibefab/README.md)" .Values.image.repository) (toString .Values.image.tag) -}}
{{- end -}}

{{/* the Secret with Claude's keys: one of yours, one of this chart, or none */}}
{{- define "vibefab.claudeSecret" -}}
{{- if .Values.claude.existingSecret -}}
{{- .Values.claude.existingSecret -}}
{{- else if or .Values.claude.apiKey .Values.claude.oauthToken -}}
{{- printf "%s-claude" (include "vibefab.fullname" .) -}}
{{- end -}}
{{- end -}}

{{- define "vibefab.publicHost" -}}
{{- if .Values.publicHost -}}
{{- .Values.publicHost -}}
{{- else if .Values.ingress.enabled -}}
{{- .Values.ingress.host -}}
{{- end -}}
{{- end -}}
