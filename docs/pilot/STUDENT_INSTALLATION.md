# Pilot: installing the SecureC Exam client

For participants in a **non-graded pilot**. Read all of it before you start; it takes about ten
minutes to follow. What the application does on your laptop is described in the
[Student guide](../STUDENT_GUIDE.md), section 7, and in the pilot privacy notice you were given.

| Filled in by the instructor before this page is handed out | |
| --- | --- |
| Where to download the installer (institution channel only) | ______ |
| File name | ______ |
| File size in bytes | ______ |
| SHA-256 of the file | ______ |
| Examination server address, if the application asks for it | ______ |
| Pilot contact | ______ |

## Read this first

- **The pilot build is not code-signed.** A signature is how Windows knows who published a
  program. The project has no signing certificate yet, so Windows will tell you the publisher is
  unknown and ask you to confirm. That warning is correct, and this page tells you what to check
  before you confirm.
- **You are never asked to weaken your laptop.** Do not switch off antivirus, SmartScreen, Smart
  App Control, the firewall or any other protection, do not add exclusions, and do not run anything
  as administrator. If someone tells you to do so for this pilot, that is a mistake: tell the pilot
  contact.
- **If your laptop refuses the installer, stop.** You will use an institution machine on the day.
  That is an expected outcome and it is useful for the pilot to know.
- Windows 11, or Windows 10 version 2004 or later, on a 64-bit Intel or AMD processor. Only
  Windows 11 has been tried so far. There is no installer for macOS or Linux: tell the pilot
  contact and you will be given an institution machine.
- The installer has been built but **has never been run by the project**. You are among the first
  to run it. The wording of the Windows messages below is what Windows normally shows for an
  unsigned program; it was not observed with this file. Please note what you actually see.

## Step 1. Download

Download the installer only from the place named in the box above. Do not use a copy from a
friend, a chat group or a search result.

Your browser may warn that the file "isn't commonly downloaded" and ask whether to keep it. That
is the browser's own confirmation for a file it has not seen before. Keep the file, then do step 2
before you open it.

## Step 2. Verify the checksum

A checksum (SHA-256) is a fingerprint of the file. If one byte differs, the fingerprint differs.
Compare the fingerprint of your download with the one in the box above.

Open **PowerShell** (Start menu, type `powershell`) and run, with the file name from the box:

```powershell
Get-FileHash -Algorithm SHA256 "$HOME\Downloads\FILE-NAME-FROM-THE-BOX.exe"
```

or, in **Command Prompt**:

```
certutil -hashfile "%USERPROFILE%\Downloads\FILE-NAME-FROM-THE-BOX.exe" SHA256
```

Compare all 64 characters with the box. Upper and lower case do not matter. To let PowerShell
compare, paste the published value between the quotes; it prints `True` or `False`:

```powershell
(Get-FileHash -Algorithm SHA256 "$HOME\Downloads\FILE-NAME-FROM-THE-BOX.exe").Hash -eq "PUBLISHED-VALUE"
```

- **They match:** you have exactly the file the instructor published. Go to step 3.
- **They differ:** delete the file. Do not run it. Download again from the place in the box; if it
  still differs, tell the pilot contact.

What a matching checksum does and does not tell you: it tells you the file was not damaged or
swapped on the way to you. It does not tell you who built it. For that you are relying on the
institution's channel and on the instructor, which is why you download only from there.

## Step 3. Run the installer

Double-click the file. Depending on your version of Windows and how you downloaded it, you will
see one of these.

**"Windows protected your PC"** (Microsoft Defender SmartScreen). This appears for a downloaded
program that is not signed or not yet widely known. Choose **More info**. Windows then shows the
file name and *Publisher: Unknown publisher*, with the buttons **Run anyway** and **Don't run**.

- Choose **Run anyway** only if the checksum matched in step 2 and the file name shown is the one
  you checked. This is Windows' own confirmation; you are not turning anything off.
- If you did not do step 2, or it did not match, choose **Don't run**.

**"The publisher could not be verified. Are you sure you want to run this software?"** This is the
older form of the same question, shown for example when the file was copied from a network folder.
The same rule applies: **Run** only after a matching checksum.

**Anything that does not offer a way to continue**, for example a message that Smart App Control
blocked the app, that your antivirus removed or quarantined the file, that your organisation does
not allow it, or a request for an administrator password. **Stop here.** Do not change any setting
to get past it. Write down the message and tell the pilot contact. You will use an institution
machine.

The installer is configured to install for your Windows account only and not to ask for
administrator rights. It shows each step, puts a shortcut on the desktop and does not start the
application when it finishes.

## Step 4. Start it once

- Start **SecureC Exam** from the desktop shortcut.
- If it shows **Examination server**, type the address from the box into **Server address** and
  press **Connect**. The address starts with `https://`.
- You should now see **Sign in**. Stop here: you receive your sign-in details in the room on the
  pilot day. Close the window.

Tell the pilot contact, by the date you were given: your Windows version, which of the messages in
step 3 you saw, and whether you reached **Sign in**.

## On the pilot day

Bring the laptop and its charger. Before you start the application, close video-call,
screen-sharing, screen-recording and remote-access programs, and unplug any second screen. The
application checks for them and tells you; it never closes anything itself. More in the
[Student guide](../STUDENT_GUIDE.md), sections 1 to 5.

## Removing it afterwards

- **Settings → Apps → Installed apps** (Windows 10: **Apps & features**), choose **SecureC Exam**,
  **Uninstall**.
- The uninstaller leaves the application's own data folder behind on purpose. To remove
  everything, delete the folder `SecureC Exam` inside `%APPDATA%` (paste `%APPDATA%` into the
  address bar of File Explorer).

By design the application installs no service, driver or scheduled task, changes no Windows
setting, and leaves nothing running once you have closed it. Nobody has yet checked this after a
real installation. If you find otherwise, that is a defect: please report it on the feedback form.
