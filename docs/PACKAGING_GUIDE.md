# Packaging guide

How to build, configure, sign and distribute the SecureC Exam student client
(`apps/student-desktop`).

> **Status.**
> - A Windows installer build may have been attempted on the development machine. Whether it was,
>   and what happened, is recorded in [TESTING_REPORT.md](TESTING_REPORT.md). This guide does not
>   assert that any installer has been built, installed or run.
> - **Written but not run:** the macOS (DMG) and Linux (AppImage, DEB) targets, the
>   `.github/workflows/package.yml` workflow, code signing and notarisation. The macOS and Linux
>   platform adapters inside the client have never executed either.
> - No installer has been through an install, upgrade or uninstall test on any platform. The effect
>   of the Electron fuses and of asar integrity validation on a packaged build is unverified.

Contents

1. [What a build contains](#1-what-a-build-contains)
2. [Prerequisites](#2-prerequisites)
3. [Pointing the client at your server](#3-pointing-the-client-at-your-server)
4. [Building](#4-building)
5. [Hardening built into the package](#5-hardening-built-into-the-package)
6. [Code signing and notarisation](#6-code-signing-and-notarisation)
7. [Versioning and the minimum client version](#7-versioning-and-the-minimum-client-version)
8. [Distributing and updating](#8-distributing-and-updating)
9. [The packaging workflow](#9-the-packaging-workflow)
10. [Before you distribute: checklist](#10-before-you-distribute-checklist)
11. [Known gaps in the packaging files](#11-known-gaps-in-the-packaging-files)

---

## 1. What a build contains

The packaged application has no runtime `node_modules`.

| Part | Built by | Output |
| --- | --- | --- |
| Renderer (React, Monaco) | `vite build` | `apps/student-desktop/dist/` (static files) |
| Main process and preload | `scripts/build-main.mjs` (esbuild) | `dist-electron/main.cjs`, `dist-electron/preload.cjs`: single bundled CommonJS files whose only external module is `electron` |
| Installer | `electron-builder` with `electron-builder.yml` | `apps/student-desktop/release/` |

`electron-builder.yml` packages `dist/**`, `dist-electron/**` and `package.json` into an asar
archive. Native-module rebuilding is switched off because there are no native modules
(ADR-012 in [ARCHITECTURAL_DECISIONS.md](../ARCHITECTURAL_DECISIONS.md)): platform probes use
operating-system commands instead.

| Platform | Target | Architectures | File name |
| --- | --- | --- | --- |
| Windows | NSIS installer | x64 | `SecureC-Exam-Setup-<version>-x64.exe` |
| macOS | DMG | x64, arm64 | `SecureC-Exam-<version>-<arch>.dmg` |
| Linux | AppImage and DEB | x64 | `SecureC-Exam-<version>-<arch>.AppImage`, `.deb` |

Application identifier: `edu.securec.exam.student`. Product name: `SecureC Exam`.

## 2. Prerequisites

- The development setup from [DEVELOPMENT_SETUP.md](DEVELOPMENT_SETUP.md): Node.js, `npm install`
  at the repository root, and the Electron runtime downloaded with
  `node node_modules/electron/install.js`.
- **Build each platform on that platform.** The workflow file uses a Windows, a macOS and a Linux
  runner for exactly this reason. Cross-building has not been tried.
- Internet access for the first build: electron-builder downloads its own helper tools (for example
  NSIS) on first use.
- For signed builds, the certificates described in section 6.

## 3. Pointing the client at your server

The client decides its server address in this order (`apps/student-desktop/electron/config.ts`):

1. **A provisioned file**, `securec.config.json`, in the packaged application's resources folder.
   This **locks** the address: the student is not asked and cannot change it.
2. `SECUREC_SERVER_URL`, in an **unpackaged** development build only. A packaged build ignores it.
3. The address the student typed on first run, stored in the client's settings.

For any real examination use the first option.

### Provisioning an installer

Create `apps/student-desktop/provisioning/securec.config.json` before building. The folder is in
the repository with a `README.md` describing the file; the file itself is ignored by Git, so that
one institution's address is not built into another's installer by accident:

```json
{ "serverUrl": "https://exam.example.edu" }
```

`electron-builder.yml` copies that one file, and nothing else from the folder, into the
application's resources folder (`extraResources`), where the client reads it at start-up. Without
the file the build still succeeds and the client asks each student for the address.

Fields:

| Field | Meaning |
| --- | --- |
| `serverUrl` | The origin of your server. Must be `https://`. No user name, password or path |
| `allowInsecureHttp` | `true` permits a plain `http://` address on a non-loopback host. For a pilot on an isolated network only: sign-in secrets and student code would cross the network unencrypted, and the server refuses to run in production mode without `https` |

Rules worth knowing:

- An invalid `serverUrl` is **ignored silently**, not treated as an error: the client then falls
  back to asking the student, and the address is not locked. After building, start the client and
  confirm that it goes straight to sign-in and that the server address cannot be edited.
- An `http://` address on `localhost` or a loopback address is always accepted; it is meaningful
  only on a developer's machine.
- The file is not a secret, but it is part of the build: an installer provisioned for one server
  should not be handed to another institution.

### Without provisioning

The student types the address. The main process accepts it only if it is a valid `https` origin
(subject to the rules above) and `GET <address>/api/v1/health` answers as a SecureC Exam server; it
then shows the institution name the server reports and remembers the address. This is convenient
for a demonstration and wrong for an examination: a student could be talked into typing a look-alike
address.

### Certificates

The client does no certificate pinning and adds no certificate authority. Your server certificate
must chain to an authority the student's operating system already trusts
([INSTALLATION.md](INSTALLATION.md#43-certificates)).

## 4. Building

From the repository root:

```sh
npm run package:win   -w @securec/student-desktop     # on Windows
npm run package:mac   -w @securec/student-desktop     # on macOS
npm run package:linux -w @securec/student-desktop     # on Linux
```

Each script runs `npm run build` (type check, renderer build, main-process bundle) and then
`electron-builder` for that platform. Installers appear in `apps/student-desktop/release/`.

Without signing credentials in the environment the result is **unsigned** (section 6).

**Icon.** The repository ships no icon, so a build made as-is carries Electron's default one. Before
a build meant for students, add `icon.ico`, `icon.icns` and `icon.png` to
`apps/student-desktop/build-resources/` (its `README.md` gives the formats).

**Checksums.** A local build writes none (the packaging workflow does; section 9). Create them
yourself and publish them beside the installers:

```powershell
Get-FileHash -Algorithm SHA256 apps\student-desktop\release\SecureC-Exam-Setup-0.1.0-x64.exe
```

```sh
sha256sum apps/student-desktop/release/*.AppImage apps/student-desktop/release/*.deb
shasum -a 256 apps/student-desktop/release/*.dmg
```

Platform notes:

- **Windows.** The installer is per-user (`perMachine: false`, `allowElevation: false`): it needs no
  administrator rights, lets the user see each step (`oneClick: false`), does not let them choose
  another folder, creates a desktop shortcut, does not start the application when it finishes, and
  leaves the application's user data in place on uninstall so an unsynchronised recovery copy is not
  destroyed by accident. A failure while electron-builder unpacks its signing helper, complaining
  about a symbolic-link privilege, has been widely reported for electron-builder on Windows; the
  usual remedies are Windows Developer Mode or an elevated shell. See
  [TESTING_REPORT.md](TESTING_REPORT.md) for what happened here.
- **macOS.** Hardened runtime is on and `notarize: true` is set, so a build expects the Apple
  credentials in section 6. How the build behaves without them has not been observed.
- **Linux.** The DEB declares its dependencies (`libgtk-3-0`, `libnotify4`, `libnss3`, `libxss1`,
  `libxtst6`, `xdg-utils`, `libatspi2.0-0`, `libuuid1`, `libsecret-1-0`). The list was written from
  Electron's usual requirements and has not been checked against a real distribution.
  `libsecret` matters: recovery copies are encrypted only where the operating system provides a key
  store. Without a keyring the client stores them unencrypted and reports that in preflight.

## 5. Hardening built into the package

**Electron fuses** (`electronFuses` in `electron-builder.yml`) are flipped at packaging time. They
switch off ways of running other code inside the shipped application:

| Fuse | Setting | Effect |
| --- | --- | --- |
| `runAsNode` | off | `ELECTRON_RUN_AS_NODE` cannot turn the binary into a plain Node.js |
| `enableNodeOptionsEnvironmentVariable` | off | `NODE_OPTIONS` is ignored |
| `enableNodeCliInspectArguments` | off | `--inspect` and related arguments are ignored |
| `enableEmbeddedAsarIntegrityValidation` | on | The asar archive is checked against a hash embedded in the binary |
| `onlyLoadAppFromAsar` | on | Application code is loaded only from the asar archive |
| `enableCookieEncryption` | on | Cookies on disk are encrypted |
| `loadBrowserProcessSpecificV8Snapshot` | off | Default |
| `grantFileProtocolExtraPrivileges` | off | `file://` pages get no extra privileges; the client serves its pages from its own `app://securec` scheme |

**In the application itself**, and therefore present in every build: the renderer is sandboxed with
context isolation; the preload exposes a small validated bridge; requests are limited to the
configured server; a packaged build exits if started with a remote-debugging or inspector switch; a
packaged build ignores every development environment variable (`SECUREC_SERVER_URL`,
`SECUREC_ALLOW_INSECURE_HTTP`, `SECUREC_DEV_SERVER_URL`, `SECUREC_USER_DATA_DIR`, `SECUREC_E2E`);
only one instance can run.

What this does **not** mean: the student owns the laptop and can still modify or replace the
application. Fuses and signing raise the effort and make tampering detectable to the operating
system; they do not make the client trustworthy. The server treats every client as untrusted for
exactly that reason ([SECURITY_MODEL.md](SECURITY_MODEL.md)).

These settings have been reviewed as configuration only. Whether a packaged build starts correctly
with all of them, on each platform, is one of the first things to check.

## 6. Code signing and notarisation

**Required before distribution to students; not configured in this repository.** No certificate was
available during development and no signed build has been produced.

Why it matters:

- An unsigned Windows installer triggers SmartScreen warnings, and students will be trained to click
  through them, which is the opposite of what an examination client should teach.
- An unsigned or un-notarised macOS application is blocked by Gatekeeper; on Apple silicon unsigned
  code does not run at all.
- A signature is how a student, and you, can tell your build from a modified one.

electron-builder reads signing material from environment variables (the names the workflow file
passes through):

| Platform | Variables | What they are |
| --- | --- | --- |
| Windows | `CSC_LINK`, `CSC_KEY_PASSWORD` | A code-signing certificate (base64 or path to a `.pfx`) and its password |
| macOS | `CSC_LINK`, `CSC_KEY_PASSWORD` | A "Developer ID Application" certificate |
| macOS notarisation | `APPLE_ID`, `APPLE_APP_SPECIFIC_PASSWORD`, `APPLE_TEAM_ID` | Used because `mac.notarize` is `true` |
| Linux | none | AppImage and DEB are not signed by this configuration; publish checksums |

Keep certificates and passwords in your CI's secret store or a hardware token, never in the
repository or in `.env`. Many certificate authorities now issue Windows code-signing keys only on
hardware or cloud key stores, which needs a different electron-builder signing setup from the
variables above; plan for that with your certificate provider.

Unsigned builds are acceptable for a developer's own testing and, with students told in advance what
warning to expect, for a small supervised pilot. Not beyond that.

## 7. Versioning and the minimum client version

- The client's version is `version` in `apps/student-desktop/package.json` (currently `0.1.0`). It
  appears in the installer's file name and is what the client reports to the server.
- Accepted forms: one to four dot-separated numbers, optionally followed by `+` or `-` and a
  suffix, for example `0.2.0` or `0.2.0-rc1`.
- When a student joins an examination the server compares that version with the examination's own
  minimum (set in the examination's details in the portal) or, if none is set, with
  `SECUREC_MIN_CLIENT_VERSION`. An older client is refused with HTTP 426 and the code
  `CLIENT_VERSION_REJECTED`; the message names the required and the current version. The same
  comparison appears as a preflight check.
- `GET /api/v1/health` publishes the server's minimum, and the client reads it when it checks a
  server address.
- The version is **reported by the client** and can be forged by a modified one. The minimum is a
  compatibility gate that keeps honest students on a working build. It is not a security control.

Release routine:

1. Change `version` in `apps/student-desktop/package.json`; keep the root `package.json`, the other
   workspaces and the backend's version in step, and add an entry to `CHANGELOG.md`.
2. Build on each platform, sign, compute checksums.
3. Install the new build over the old one on a test laptop and run the practice examination.
4. Distribute (section 8).
5. Only after students have had time to install it, raise `SECUREC_MIN_CLIENT_VERSION` (or the
   minimum on the specific examination). Raising it first locks everyone out.

## 8. Distributing and updating

- **Channel.** Use an institution-controlled, authenticated channel: the learning-management
  system or an internal file share. Do not use a public repository or public storage links for
  examination builds.
- **Integrity.** Publish the SHA-256 of each installer beside it and in the instructions to
  students. With signed builds, also state the publisher name students should see.
- **No automatic update.** The client contains no updater and `publish` is `null` in
  `electron-builder.yml`. A new version is distributed the same way as the first and installed over
  the old one. Upgrading in place has not been tested.
- **Timing.** Never ship a new client in the days immediately before an examination without a mock
  examination on that exact build.
- **Uninstalling.** Through the operating system. The client installs no services, drivers, browser
  extensions or scheduled tasks, and changes no operating-system security settings. On Windows the
  user-data folder is left behind and can be deleted by hand.

Student-facing instructions are in [STUDENT_GUIDE.md](STUDENT_GUIDE.md).

## 9. The packaging workflow

> **Written but not run.** `.github/workflows/package.yml` has never executed.

It is triggered manually or by a tag matching `v*`, and runs one job per platform (Windows, macOS,
Linux). Each job installs dependencies, downloads the Electron runtime, and then:

1. **provisions the server address** if the repository variable `SECUREC_SERVER_URL` is set
   (Settings, Variables), by writing `provisioning/securec.config.json` with that address. Without
   the variable the installers ask each student for the address;
2. runs the platform's `package:*` script with the signing variables from repository secrets;
3. **writes a checksum** file, `<installer>.sha256`, beside every installer, in the format
   `sha256sum --check` reads;
4. uploads the installers and checksum files from `apps/student-desktop/release/` as an artifact.

Before relying on it:

- it adds no icon; commit the icon files to `build-resources/` first;
- with no secrets configured it produces unsigned builds, and the macOS job's behaviour with
  `notarize: true` and no Apple credentials is unknown;
- a checksum from the same job protects against a damaged download, not against a compromised
  build; a signature is what identifies the publisher;
- artifacts of a private repository are still downloadable by everyone with access to it; treat
  examination builds accordingly.

## 10. Before you distribute: checklist

For each platform you intend to support, on real hardware of the kind students own:

- [ ] The installer is signed (and notarised on macOS); the operating system shows your publisher
      name and no warning.
- [ ] The SHA-256 you publish matches the file students download.
- [ ] Installs without administrator rights (Windows) and starts.
- [ ] Goes straight to sign-in for your server; the server address cannot be changed.
- [ ] Starting it with `--remote-debugging-port=9222` or `--inspect` makes it exit.
- [ ] Setting `SECUREC_SERVER_URL` in the environment has no effect.
- [ ] A second copy cannot be started while the first is running.
- [ ] Preflight reports each capability truthfully for that platform, and nothing that is unknown is
      shown as passed.
- [ ] Real examination mode (not the test dry-run): kiosk window, content protection, focus-loss
      detection, and the emergency exit, which must always release the screen.
- [ ] Paste from another application is blocked in the editor; copy and paste inside the editor
      still work.
- [ ] A complete practice examination: sign in, join, write, compile and run, lose and regain the
      network, kill and restart the client, submit, receive a receipt.
- [ ] Installing a newer build over this one keeps the settings and any recovery copy.
- [ ] Uninstalling leaves nothing running and nothing but the user-data folder behind.
- [ ] The result of each item is written into [PLATFORM_COMPATIBILITY.md](PLATFORM_COMPATIBILITY.md)
      with the operating-system version and date.

The automated end-to-end tests do not cover the kiosk, content-protection and real-clipboard items:
they run with a hidden window, a dry-run examination mode and synthetic clipboard events so as not
to take over the developer's machine.

## 11. Known gaps in the packaging files

Found by reading the configuration. The first three rows were defects that have been corrected; the
corrections, like the rest of the packaging configuration, have not been run.

| Where | State |
| --- | --- |
| `electron-builder.yml`, `directories.buildResources: build-resources` | The folder now exists with a `README.md` naming the icon files an institution adds. **No icon is shipped**: a build made as-is still carries Electron's default icon |
| `electron-builder.yml`, `extraResources` from `provisioning` | The folder now exists with a `README.md` giving the file name and format. The provisioning file itself is yours to add and is ignored by Git (section 3) |
| `.github/workflows/package.yml` | Now writes the `.sha256` files it uploads and can provision the server address from a repository variable (section 9) |
| `electron-builder.yml`, `mac.notarize: true` | Assumes Apple credentials; no entitlements file is specified, so electron-builder's defaults apply. Untested |
| `electron-builder.yml`, `deb.depends` | Unverified against any distribution |
| Updates | No updater; in-place upgrade untested |
| macOS and Linux | The client's platform adapters for both have never run; an installer that builds is not evidence that the client works there |

See also [PLATFORM_COMPATIBILITY.md](PLATFORM_COMPATIBILITY.md) and
[KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
