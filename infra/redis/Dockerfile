# Redis 7 (broker, cache, rate limiting, OTP). Imagem própria só para aplicar as correções de
# segurança do Alpine (apk upgrade): a 7.4.12-alpine oficial traz busybox e openssl com CVEs HIGH
# corrigíveis (Trivy, 02/12/2026) e ainda não há etiqueta nova. Base fixada por digest.
FROM redis:7.4.12-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe
RUN apk upgrade --no-cache
USER redis
