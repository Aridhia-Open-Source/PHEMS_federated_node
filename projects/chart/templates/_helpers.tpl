{{/*
A password, base64-encoded: the existing Secret's value if there is one, otherwise a new
random one. Copied from fn.dbPassword in the federated-node chart.
*/}}
{{- define "projects.password" -}}
{{- $existing := lookup "v1" "Secret" .namespace .name -}}
{{- index (($existing).data | default dict) .key | default (randAlphaNum 24 | b64enc) -}}
{{- end -}}
{{/*
The name of the release's database: its Deployment, Service, volume claim, init Job and TLS Secret are named from it, so
several releases (one per project) can share a namespace.
*/}}
{{- define "projects.db" -}}
{{ .Release.Name }}-db
{{- end -}}
