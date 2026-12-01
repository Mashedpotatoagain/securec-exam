# Packaging guide

How to build, configure, sign and distribute the SecureC Exam student client
(`apps/student-desktop`).

> **Status on 2026-11-26, except the Windows installer, which was rebuilt on 2026-12-01.**
> - **Windows x64:** an unsigned NSIS installer has been built, on the development machine
>   (Windows 11 Pro, build 26200). It has never been installed. The copy on disk was built after
>   the client's unit tests and end-to-end suite had passed on the same source; section 4.1 gives
>   its build time, size and checksum. Earlier builds, the first of them made at 04:14 on
>   2026-11-26, predate later fixes to the client and must not be used.
> - **macOS (Apple Silicon and Intel):** Blocked by external requirements: on 2026-11-26 the
>   project owner postponed macOS testing and development until a Mac is available. No installer
>   exists. Nothing has been built. No Mac was available.
> - **Linux:** no package exists. Nothing has been built. No Linux host was available.
> - **Signing and notarisation:** not configured. No signing identity was available on any
>   platform.
> - **Written but not run:** the macOS and Linux targets in `electron-builder.yml`, the
>   `.github/workflows/package.yml` workflow, and everything in section 6. The macOS and Linux
>   platform adapters inside the client have never executed either.
> - No installer has been through an install, upgrade or uninstall on any platform. The effect of
>   the Electron fuses and of asar integrity validation has been seen only as far as "an earlier
>   unpacked Windows build started and showed its first window" (`docs/TESTING_REPORT.md`).

Contents

1. [What a build contains](#1-what-a-build-contains)
2. [Prerequisites](#2-prerequisites)
3. [Pointing the client at your server](#3-pointing-the-client-at-your-server)
4. [Building, platform by platform](#4-building-platform-by-platform)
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
operating-system commands instead. The two shared packages are consumed as TypeScript source and
need no build step of their own.

What the configuration asks for, and what exists:

| Platform | Target | Architectures | File name | Exists? |
| --- | --- | --- | --- | --- |
| Windows | NSIS installer | x64 | `SecureC-Exam-Setup-<version>-x64.exe` | One build, see section 4.1 |
| macOS | DMG | arm64 and x64, as two separate files (not a universal binary) | `SecureC-Exam-<version>-arm64.dmg`, `SecureC-Exam-<version>-x64.dmg` | No |
| Linux | AppImage and DEB | x64 | `SecureC-Exam-<version>-<arch>.AppImage`, `SecureC-Exam-<version>-<arch>.deb`, where `<arch>` is electron-builder's name for the format (expected `x86_64` and `amd64`; not observed) | No |

Application identifier: `edu.securec.exam.student`. Product name: `SecureC Exam`.

## 2. Prerequisites

**Build each platform on that platform.** Cross-building has not been tried and is not described.

Versions. The first column is what was used for the one build that exists; the others are what the
configuration and the workflow file assume, and are unverified.

| | Windows x64 (used) | macOS (assumed) | Ubuntu (assumed) |
| --- | --- | --- | --- |
| Operating system | Windows 11 Pro, build 26200 | macOS 14 (the workflow's runner), on Apple Silicon or Intel hardware | Ubuntu 24.04 LTS, x64 (the workflow's runner) |
| Node.js | 24.18.1 (`package.json` requires 22 or later) | 24 | 24 |
| npm | 12.0.2 | as shipped with Node.js 24 | as shipped with Node.js 24 |
| Electron | 45.5.0 | same | same |
| electron-builder | 26.18.0 | same | same |
| TypeScript, Vite, esbuild | 7.0.2, 8.3.8, 0.28.2 | same | same |
| Shell | PowerShell 7.7.0 | zsh or bash | bash |
| Platform tools | None. No compiler and no Visual Studio: there are no native modules | Xcode command-line tools (for `codesign` and notarisation). Version not determined | Not determined. electron-builder fetches its own packaging helpers; whether Ubuntu needs anything installed for the DEB has not been checked |
| Signing material | A code-signing certificate (section 6). Not available | A "Developer ID Application" certificate and Apple notarisation credentials (section 6). Not available | None: these formats are not signed by this configuration |

The exact versions of every JavaScript dependency are in `package-lock.json`.

Also needed everywhere:

- The repository, with dependencies installed at its root (commands in section 4).
- Internet access for the first build. electron-builder downloads its helper tools on first use.
  On the Windows development machine they are in `%LOCALAPPDATA%\electron-builder\Cache`
  (`nsis-3.0.4.1`, `nsis-resources-3.4.1`, `7zip`).
- The Electron runtime, which npm 12 does not download by itself:
  `node node_modules/electron/install.js`.

Python, the server and the worker are **not** needed to build the client.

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
| `allowInsecureHttp` | `true` permits a plain `http://` address on a non-loopback host. For a pilot on an isolated network only: sign-in secrets and student code would cross the network unencrypted, and the server refuses to run in production mode without `https`. Whether a packaged client can actually talk to such a server has never been tried |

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

**Builds made from source older than 2026-11-26 could not accept a typed address at all.** The
client's own request filter cancelled that health check, because the address being verified was
not yet the configured server. The Windows installer built at 04:14 on that day was such a build;
the one now on disk (section 4.1) was built from the corrected source.
The correction (`electron/serverCheck.ts`, `electron/lockdown.ts`) is covered by unit tests; it
has not been seen working in a running application. Manual
test W-02 in [MANUAL_PLATFORM_TESTS.md](MANUAL_PLATFORM_TESTS.md) is where that is checked.

### Certificates

The client does no certificate pinning and adds no certificate authority. Your server certificate
must chain to an authority the student's operating system already trusts
([INSTALLATION.md](INSTALLATION.md#43-certificates)).

## 4. Building, platform by platform

Every platform starts the same way, from the repository root. `npm ci` installs exactly what
`package-lock.json` records; it is what the workflow file uses and has not been run on the
development machine, where `npm install` (through `scripts/setup/setup-dev.ps1`) was used instead.

Each `package:*` script runs `npm run build` (type check, renderer build, main-process bundle) and
then `electron-builder` for that platform. Output always goes to `apps/student-desktop/release/`.
Without signing credentials in the environment the result is unsigned (section 6).

**Icon.** The repository ships no icon, so a build made as-is carries Electron's default one.
Before a build meant for students, add `icon.ico`, `icon.icns` and `icon.png` to
`apps/student-desktop/build-resources/` (its `README.md` gives the formats).

### 4.1 Windows x64

| | |
| --- | --- |
| Status of the build | Tested in development: built, unsigned, on Windows 11 Pro build 26200, after the client fixes of the readiness cycle (the unit tests, 180, and the end-to-end suite, 2, passed on the same source immediately before) |
| Status of the installer | Implemented but untested: never installed, upgraded or uninstalled |
| Blocker | For testing: none; it needs the owner at the machine ([MANUAL_PLATFORM_TESTS.md](MANUAL_PLATFORM_TESTS.md)). For distribution: no code-signing certificate, and no icon |
| On disk | `apps/student-desktop/release/SecureC-Exam-Setup-0.1.0-x64.exe`, 123,053,401 bytes, built 2026-12-01 13:29:32 +05:30, SHA-256 `00EBD9CEDD013CB7354133AE2BCAD78BD5EDC2401F4B9B70C91F7D37197863FB`, not signed, no server address provisioned. It is the build for the manual tests ([MANUAL_PLATFORM_TESTS.md](MANUAL_PLATFORM_TESTS.md)); **not for distribution** (unsigned, default icon). If the client source has changed since that time, rebuild before testing |

Commands (PowerShell 7):

```powershell
cd D:\Moawapang\CODE                       # the repository root
$env:PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = '1'
npm ci --no-audit --no-fund                # or: pwsh scripts/setup/setup-dev.ps1
node node_modules\electron\install.js
npm run typecheck -w @securec/student-desktop
npm test -w @securec/student-desktop
npm run package:win -w @securec/student-desktop
```

Output, in `apps\student-desktop\release\`:

- `SecureC-Exam-Setup-<version>-x64.exe`, the installer. A build replaces a file of the same name.
- `SecureC-Exam-Setup-<version>-x64.exe.blockmap`, used only by updaters; not distributed.
- `win-unpacked\`, the application as it will be installed.
- `builder-debug.yml`, the effective installer script.

Checksum:

```powershell
$installer = Get-Item apps\student-desktop\release\SecureC-Exam-Setup-0.1.0-x64.exe
$hash = (Get-FileHash -Algorithm SHA256 $installer).Hash.ToLower()
"$hash  $($installer.Name)" | Set-Content -Encoding ascii "$($installer.FullName).sha256"
Get-Content "$($installer.FullName).sha256"
```

The second-to-last line writes `<installer>.sha256` in the format `sha256sum --check` reads, the
same as the workflow. To check a downloaded copy on Windows:

```powershell
(Get-FileHash -Algorithm SHA256 .\SecureC-Exam-Setup-0.1.0-x64.exe).Hash.ToLower()   # compare by eye with the published value
```

What the installer is configured to do (`nsis` in `electron-builder.yml`): install for the current
user without administrator rights (`perMachine: false`, `allowElevation: false`), show each step
(`oneClick: false`), not offer another folder, create a desktop shortcut, not start the application
when it finishes, and leave the application's user data in place on uninstall so that an
unsynchronised recovery copy is not destroyed by accident. None of this has been observed.

A failure while electron-builder unpacks a signing helper, complaining about a symbolic-link
privilege, has been widely reported for electron-builder on Windows. Whether it occurred on the
development machine was not recorded; the build that exists completed.

### 4.2 macOS on Apple Silicon (arm64)

| | |
| --- | --- |
| Status | Blocked by external requirements: on 2026-11-26 the project owner postponed macOS testing and development until a Mac is available. The target is configured and has never been built. **No DMG exists** |
| Blocker | No Mac; no "Developer ID Application" certificate; no Apple notarisation credentials |

The configuration builds for both Mac architectures in one run:

```sh
cd /path/to/repository
PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm ci --no-audit --no-fund
node node_modules/electron/install.js
npm run typecheck -w @securec/student-desktop
npm test -w @securec/student-desktop
export CSC_LINK=...  CSC_KEY_PASSWORD=...                                  # section 6
export APPLE_ID=...  APPLE_APP_SPECIFIC_PASSWORD=...  APPLE_TEAM_ID=...    # section 6
npm run package:mac -w @securec/student-desktop
```

Expected output, in `apps/student-desktop/release/`: `SecureC-Exam-<version>-arm64.dmg` and
`SecureC-Exam-<version>-x64.dmg`.

To build the Apple Silicon file only, name the target and the architecture on the command line
(electron-builder then uses those and not the list in the configuration; read from
`node_modules/app-builder-lib/out/targets/targetFactory.js` of the pinned version, not run):

```sh
cd apps/student-desktop
npm run build
npx electron-builder --mac dmg --arm64
```

Checksum:

```sh
cd apps/student-desktop/release
for f in *.dmg; do shasum -a 256 "$f" > "$f.sha256"; cat "$f.sha256"; done
shasum -a 256 --check SecureC-Exam-0.1.0-arm64.dmg.sha256
```

Notes, all unverified:

- Hardened runtime is on and `notarize: true` is set, so the build expects the credentials above.
  How it behaves without them has not been observed. This guide gives no way of running an
  unsigned or un-notarised build on a Mac: the fix for a refused build is to sign and notarise it.
- No entitlements file is named, so electron-builder's default applies
  (`node_modules/app-builder-lib/templates/entitlements.mac.plist`: JIT, unsigned executable
  memory, and library validation disabled). Whether that set is right for this application has
  not been reviewed against a real build.
- The application is written to need no Accessibility, Screen Recording or Full Disk Access
  permission.

### 4.3 macOS on Intel (x64)

| | |
| --- | --- |
| Status | Blocked by external requirements, for the reason given in 4.2. **The configuration supports it**: `mac.target` lists `x64` beside `arm64`, as a separate DMG. It has never been built. **No DMG exists** |
| Blocker | As 4.2. In addition, an Intel Mac is needed to *run* the result; building the x64 file on an Apple Silicon Mac is expected to work because there are no native modules, and has not been tried |

Commands: as 4.2. For the Intel file only:

```sh
cd apps/student-desktop
npm run build
npx electron-builder --mac dmg --x64
```

Expected output: `apps/student-desktop/release/SecureC-Exam-<version>-x64.dmg`. Checksum: as 4.2.

The two architectures are separate downloads. A student has to be told which one to take; a
universal build is not configured.

### 4.4 Ubuntu (X11 and Wayland)

| | |
| --- | --- |
| Status | Implemented but untested: the targets are configured and have never been built. **No AppImage and no DEB exist** |
| Blocker | Blocked by external requirements: no Linux host |

**X11 and Wayland use the same package.** There is one build; the client reads the session type at
run time (`sessionType` in `platform/linux.ts`, from `XDG_SESSION_TYPE`, `WAYLAND_DISPLAY` and
`DISPLAY`) and reduces what it claims on Wayland. Nothing is chosen at build time.

```sh
cd /path/to/repository
PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm ci --no-audit --no-fund
node node_modules/electron/install.js
npm run typecheck -w @securec/student-desktop
npm test -w @securec/student-desktop
npm run package:linux -w @securec/student-desktop
```

Expected output, in `apps/student-desktop/release/`: one `.AppImage` and one `.deb` (names in
section 1).

Checksum:

```sh
cd apps/student-desktop/release
for f in *.AppImage *.deb; do sha256sum "$f" > "$f.sha256"; cat "$f.sha256"; done
sha256sum --check *.sha256
```

Notes, all unverified:

- **The DEB changes the system when it is installed, and installing it needs administrator
  rights.** `electron-builder.yml` does not replace electron-builder's default package scripts, so
  the ones shipped with the pinned version apply
  (`node_modules/app-builder-lib/templates/linux/`). Read from those templates, the install script
  registers the executable under `/usr/bin`, sets the permissions of Chromium's sandbox helper,
  refreshes the desktop and MIME databases, and, where AppArmor accepts it (Ubuntu 24.04 and
  later), copies an AppArmor profile for the application to `/etc/apparmor.d/` and loads it. That
  profile leaves the application unconfined and lets it create user namespaces, which Chromium's
  sandbox needs there. The removal script takes the link and the profile away again. This is a
  per-application entry in the operating system's security configuration, present while the
  package is installed. The statement elsewhere that the client "changes no operating-system
  setting" is true of Windows as configured and is **not** true of this DEB.
- The AppImage runs no install script and so installs no such profile. On Ubuntu 23.10 and later,
  where unprivileged user namespaces are restricted, an Electron AppImage may refuse to start for
  that reason. Try the DEB first. Do not work around a refusal by switching the sandbox off: the
  client depends on it.
- The DEB declares its dependencies (`libgtk-3-0`, `libnotify4`, `libnss3`, `libxss1`,
  `libxtst6`, `xdg-utils`, `libatspi2.0-0`, `libuuid1`, `libsecret-1-0`). The list was written
  from Electron's usual requirements and has not been checked against any release.
- `libsecret` matters: recovery copies are encrypted only where the operating system provides a
  key store. Without a keyring the client stores them unencrypted and reports that in preflight.
- On X11 the client needs `xprop` (package `x11-utils`) to identify the application that took
  focus; without it that check reports "unable to verify". It is not declared as a dependency.
- Neither format is signed by this configuration. Publish checksums.

### 4.5 Other Linux distributions

The client's operating-system check recognises three distribution identifiers: `ubuntu`, `debian`
and `fedora` (`SUPPORTED_LINUX_IDS` in `platform/detect.ts`). Any other distribution is reported as
"unable to verify", which refuses entry under the default examination policy.

| Distribution | Intended? | Package from this configuration | Status |
| --- | --- | --- | --- |
| Ubuntu | Yes | DEB, or the AppImage | Implemented but untested |
| Debian | Yes | DEB, or the AppImage | Implemented but untested. The dependency names were not checked against Debian |
| Fedora | Yes, by the client's check | The AppImage only. **No RPM target is configured** | Implemented but untested |
| Anything else (Mint, Arch, openSUSE and so on) | No. Derivatives that report their own identifier are refused by the default policy even if the package installs | The AppImage might run | Not implemented as a supported platform |

"Intended" means the code names it. None has been run, so none is supported in the sense of
having been seen to work.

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
configured server (and, while a typed address is being verified, that address's health check from
the main process); a packaged build exits if started with a remote-debugging or inspector switch; a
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
available during development and no signed build has been produced. Status on every platform:
Blocked by external requirements (no signing identity).

Why it matters:

- An unsigned Windows installer triggers SmartScreen warnings, and students would be trained to
  click through them, which is the opposite of what an examination client should teach.
- An unsigned or un-notarised macOS application is refused by Gatekeeper.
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

An unsigned build is for the developer's own testing on the developer's own machine, where the
developer knows what was built and can compare its checksum. This guide gives no instructions for
getting past an operating system's warning about an unsigned build, and students must not be given
any. The remedy for a warning is a signature.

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
- **Two builds of the same version are indistinguishable to the server.** The Windows installer
  built at 04:14 on 2026-11-26 and the ones built later, after several fixes, are all `0.1.0`;
  only the checksum tells them apart. Raise the
  version before distributing anything, so that builds can be told apart and an old one excluded
  by the minimum.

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
- **Uninstalling.** Through the operating system. The client is written to install no services,
  drivers, browser extensions or scheduled tasks. On Windows, as configured, it also changes no
  operating-system setting, and the user-data folder is left behind and can be deleted by hand.
  On Linux the DEB adds and removes the system entries described in section 4.4. None of this has
  been observed on any platform; manual test W-27 checks it on Windows.

Student-facing instructions are in [STUDENT_GUIDE.md](STUDENT_GUIDE.md).

## 9. The packaging workflow

> **Written but not run.** `.github/workflows/package.yml` has never executed.

It is triggered manually or by a tag matching `v*`, and runs one job per platform (Windows, macOS,
Linux). Each job installs dependencies with `npm ci`, downloads the Electron runtime, and then:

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
- it does not run the unit tests or the type check before packaging;
- a checksum from the same job protects against a damaged download, not against a compromised
  build; a signature is what identifies the publisher;
- artifacts of a private repository are still downloadable by everyone with access to it; treat
  examination builds accordingly.

## 10. Before you distribute: checklist

The step-by-step version of this checklist, with the expected behaviour taken from the code, a
results log and a validation matrix, is [MANUAL_PLATFORM_TESTS.md](MANUAL_PLATFORM_TESTS.md). On
2026-11-26 none of it has been run on any platform.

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
- [ ] The result of each item is written into the results log of
      [MANUAL_PLATFORM_TESTS.md](MANUAL_PLATFORM_TESTS.md), with the operating-system version, the
      installer's checksum and the date.

The automated end-to-end tests do not cover the kiosk, content-protection and real-clipboard items:
they run with a hidden window, a dry-run examination mode and synthetic clipboard events so as not
to take over the developer's machine.

## 11. Known gaps in the packaging files

Found by reading the configuration and the client.

| Where | State |
| --- | --- |
| The Windows installer in `release/` | Rebuilt from the corrected source; section 4.1 gives its build time, size and SHA-256, which must be checked before it is used. It replaces earlier builds of the same name, the first of them (04:14 on 2026-11-26) made from source in which a typed server address could never be accepted (section 3). Any later change to the client source makes it stale again: rebuild. Never installed |
| macOS, both architectures | Blocked by external requirements: postponed by the project owner on 2026-11-26 until a Mac is available |
| `electron-builder.yml`, `directories.buildResources: build-resources` | The folder exists with a `README.md` naming the icon files an institution adds. **No icon is shipped**: a build made as-is carries Electron's default icon |
| `electron-builder.yml`, `extraResources` from `provisioning` | The folder exists with a `README.md` giving the file name and format. The provisioning file itself is yours to add and is ignored by Git (section 3) |
| `.github/workflows/package.yml` | Writes the `.sha256` files it uploads and can provision the server address from a repository variable (section 9). Never run |
| `electron-builder.yml`, `mac.notarize: true` | Assumes Apple credentials; no entitlements file is specified, so electron-builder's defaults apply. Untested |
| `electron-builder.yml`, `mac.target` | Two single-architecture DMGs, no universal build. Students must pick the right one |
| `electron-builder.yml`, `linux.target` | DEB and AppImage only. Fedora, which the client's own check treats as intended, has no RPM |
| `electron-builder.yml`, `deb.depends` | Unverified against any distribution. `x11-utils` (for `xprop`) is not listed |
| DEB install and removal scripts | electron-builder's defaults: they install and remove an AppArmor profile and a link in `/usr/bin` (section 4.4). Not reviewed for this application, not run |
| Version number | Unchanged at `0.1.0` across builds that behave differently (section 7) |
| Updates | No updater; in-place upgrade untested |
| macOS and Linux | The client's platform adapters for both have never run; an installer that builds is not evidence that the client works there |

See also [PLATFORM_COMPATIBILITY.md](PLATFORM_COMPATIBILITY.md),
[MANUAL_PLATFORM_TESTS.md](MANUAL_PLATFORM_TESTS.md) and
[KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
