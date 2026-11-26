# Provisioning the student client for one institution

`electron-builder.yml` copies exactly one file from this folder into the packaged application's
resources folder: **`securec.config.json`**. Nothing else placed here is packaged (this README is
not).

When the packaged client starts it looks for that file next to its resources
(`electron/config.ts`). If it is there and valid, the server address in it is **locked**: the
student is not asked for an address and cannot change it. Use this for every real examination.

## The file

Create `securec.config.json` in this folder before running `npm run package:*`:

```json
{ "serverUrl": "https://exam.example.edu" }
```

| Field | Type | Meaning |
| --- | --- | --- |
| `serverUrl` | string | The origin of your examination server: scheme and host, optionally a port. It must be `https://`. No user name, password or path |
| `allowInsecureHttp` | boolean, optional | `true` also accepts a plain `http://` address on a host that is not the local machine. For a pilot on an isolated network only: sign-in secrets and student code would cross the network unencrypted, and the server itself refuses to run in production mode without `https` |

There are no other fields.

## Things to know

- **An invalid address is ignored without an error.** The client then falls back to asking the
  student for an address, and nothing is locked. After building, start the installed client and
  check that it goes straight to sign-in and that the server address cannot be edited.
- The file is not a secret, but it is specific to your institution. `.gitignore` keeps it out of
  version control so that it is not built into someone else's installer by accident; the packaging
  workflow can write it from a repository variable instead (see `.github/workflows/package.yml`).
- An address on `localhost` or a loopback address is accepted over plain `http`. That is only
  meaningful on a developer's machine.
- Without this file the build still succeeds; the resulting client asks each student to type the
  server address. Do not use such a build for an examination.

See `docs/PACKAGING_GUIDE.md`.
