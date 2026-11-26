# Private certificate authority for the worker (optional)

Needed only when the certificate of the backend's private worker listener (port 8443) is issued by
a certificate authority that is **not** publicly trusted, for example the institution's own.

`docker-compose.worker.yml` mounts this folder read-only into the worker container at
`/etc/securec/ca`.

1. On the worker host, copy the authority's certificate bundle (PEM, public certificates only) into
   this folder, for example `internal-ca.pem`. Make it world-readable (`chmod 644`): the worker runs
   as an unprivileged user inside the container.
2. In the worker host's `.env`, set
   `SECUREC_INTERNAL_CA_BUNDLE=/etc/securec/ca/internal-ca.pem`.
3. Restart the worker and check its log: a heartbeat that succeeds proves the certificate verified.

Leave the folder empty and the variable unset when the certificate comes from a public authority.

Do not turn certificate verification off (`SECUREC_VERIFY_TLS=0`) instead: this link carries the
worker token.

Never put a private key here. `.gitignore` ignores everything in this folder except this file.

Nothing here has been run during development. See `docs/DEPLOYMENT.md`.
