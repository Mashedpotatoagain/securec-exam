# TLS certificates for the reverse proxy

`infrastructure/deployment/docker-compose.prod.yml` mounts this folder read-only into the proxy at
`/etc/nginx/certs`. `infrastructure/nginx/nginx.conf` expects exactly these four files:

| File | Used by | Contents |
| --- | --- | --- |
| `fullchain.pem` | public listener (443) | The server certificate for the public name (`SECUREC_PUBLIC_HOST`), followed by its intermediate certificates |
| `privkey.pem` | public listener (443) | The private key for that certificate |
| `internal-fullchain.pem` | worker listener (8443) | The certificate for the name in the worker's `SECUREC_INTERNAL_API_URL`, followed by its intermediates |
| `internal-privkey.pem` | worker listener (8443) | The private key for that certificate |

The proxy does not start if any of them is missing.

## Rules

- **Never commit a key or certificate.** `.gitignore` ignores everything in this folder except this
  file. Do not weaken that rule, and do not copy these files into an image.
- Keep the folder readable by root only (`chmod 700` on the folder, `chmod 600` on the keys).
- The public certificate must chain to an authority that students' operating systems already trust.
  The student client does no pinning and installs no authority.
- The internal certificate is verified by the execution worker. If it comes from a private
  authority, give the worker that authority's bundle: see `infrastructure/deployment/worker-ca/`.
- After replacing a file, reload the proxy:
  `docker compose --env-file .env -f infrastructure/deployment/docker-compose.prod.yml exec proxy nginx -s reload`
- Renewal is not automated by this repository.

Nothing here has been run during development. See `docs/DEPLOYMENT.md`.
