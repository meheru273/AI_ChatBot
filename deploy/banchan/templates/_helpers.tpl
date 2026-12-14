{{/* Every process reads the same settings (app/config.py, stream/config.py). */}}
{{- define "banchan.env" -}}
envFrom:
  - secretRef: { name: {{ .Values.secret }} }
env:
  - { name: POSTGRES_APP_DSN, value: "postgresql://app_user:{{ .Values.postgres.appPassword }}@{{ .Values.postgres.host }}:5432/banchan" }
  - { name: MONGO_URI, value: {{ .Values.mongoUri | quote }} }
  - { name: KAFKA_BOOTSTRAP, value: {{ .Values.kafka | quote }} }
  - { name: SCHEMA_REGISTRY_URL, value: {{ .Values.schemaRegistry | quote }} }
  - { name: CORS_ORIGINS, value: {{ .Values.corsOrigins | quote }} }
{{- end }}

{{- define "banchan.locked" -}}
securityContext:
  runAsNonRoot: true
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: { drop: [ALL] }
{{- end }}
