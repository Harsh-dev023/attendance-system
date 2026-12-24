{{- define "attendance.image" -}}
{{ .root.Values.image.registry }}/attendance-{{ .name }}:{{ .root.Values.image.tag }}
{{- end -}}

{{- define "attendance.backendEnv" }}
envFrom:
  - configMapRef: { name: {{ .Release.Name }}-config }
  - secretRef: { name: {{ .Values.existingSecret }} }
{{- end }}
