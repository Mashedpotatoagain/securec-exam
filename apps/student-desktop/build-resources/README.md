# Build resources for the student client

`electron-builder.yml` names this folder as `directories.buildResources`. electron-builder looks
here for the application icon and other installer artwork. Nothing in this folder is packaged into
the application itself.

The repository ships **no icon**. A build made as-is carries Electron's default icon, which is fine
for development and wrong for distribution: students should be able to recognise the application.

## What an institution places here

| File | Used for | Format |
| --- | --- | --- |
| `icon.ico` | Windows application and installer icon | ICO containing at least a 256 x 256 image |
| `icon.icns` | macOS application and disk-image icon | ICNS |
| `icon.png` | Linux icon (AppImage and DEB) | PNG, 512 x 512 or larger |

These are electron-builder's conventional file names; with them present no change to
`electron-builder.yml` is needed. Use artwork you have the right to use, and do not imitate another
organisation's branding.

Whether a build picks these files up correctly has not been tested here, because no icon was ever
added. Check the installed application's icon after your first build.

See `docs/PACKAGING_GUIDE.md`.
