# Pilot: technical recovery procedure

What to do when something fails during a pilot. For the instructor, the invigilators and the system
administrator. Every statement about what the software does was checked against
[TROUBLESHOOTING.md](../TROUBLESHOOTING.md) and [BACKUP_AND_RECOVERY.md](../BACKUP_AND_RECOVERY.md);
the section is named in each case.

> **None of these recoveries has been drilled on a deployed server with real laptops.** The column
> "Evidence so far" uses the fixed status words of the release checklist. "Not drilled" means no
> person has carried out the staff steps anywhere. The pilots are the first drills: write down what
> happened, with an [incident report](INCIDENT_REPORT_TEMPLATE.md) for every difference.

## Rules for every failure

From [BACKUP_AND_RECOVERY.md](../BACKUP_AND_RECOVERY.md), section 6:

1. Tell participants to **leave the client open** and not to restart their laptops.
2. Write down when the problem started and when it ended.
3. **Do not restore a backup as a first reaction.**
4. A deadline is an instant stored on the server. **Time lost is not given back automatically.**
   The instructor gives it back with **Pause** and **Resume** (the paused time is added to every
   running session's deadline) or with additional time for individual participants
   (**Extensions and exceptions**).
5. Never replace a failed worker by the development runner, and never bypass a failed self-test.

Because the pilot is not graded, the instructor may also simply end it. That is a recorded
decision, not a failure of the people in the room.

## 1. A participant's client crashes or is closed

| | |
| --- | --- |
| What the software does | The server notices the new launch. With the pilot's policy the session waits (**Awaiting recovery**) until an invigilator approves it. The code is restored from the server's last revision and from the copy on the laptop. If only the page failed, the full-screen window is released at once. Sources: Troubleshooting 1, "Waiting for an invigilator"; Backup and recovery 6, "A student's client or laptop restarts"; [Student guide](../STUDENT_GUIDE.md) 16 |
| Staff steps | 1. The participant starts the client again, signs in with the same slip, enters the same access code. 2. The invigilator checks the slip against **Identity** on the record and presses **Approve recovery**. 3. Note the time lost; the instructor decides on additional time |
| If the screen stays full screen | End the application from the operating system (Ctrl+Alt+Del). Nothing persists. Report it as severity 1. Source: Troubleshooting 1, "The screen stays full-screen after a problem" |
| Evidence so far | Tested in development (end-to-end test on Windows 11 with examination mode as a dry run). Not drilled. First drill: controlled test CT-4c |

## 2. A participant's laptop cannot continue

| | |
| --- | --- |
| What the software does | A credential is bound to the first installation that used it. On another machine it is refused until a new one is issued. Only work that reached the server is available there. Sources: Troubleshooting 1, "This examination credential has already been used on another device"; [Examination-day checklist](../EXAM_DAY_CHECKLIST.md) 10 |
| Staff steps | 1. Move the participant to a spare machine. 2. **Roster → New credential** on their row (needs **May authorise recovery**; a group-limited invigilator only for their own group). 3. The participant signs in with the new credential and the same access code. 4. **Approve recovery**. 5. Note the time lost |
| Evidence so far | Tested in development (server tests of credential binding and of a session resumed on another installation). Not drilled |

## 3. One participant loses the network

| | |
| --- | --- |
| What the software does | **Connection** shows Reconnecting, then Offline. Work is saved on the laptop and sent when the connection returns. With strict connectivity editing is locked meanwhile, and compiling needs the server. When the client reports again, the session returns to active and the offline time is recorded; a network interruption is not treated as misconduct. Sources: Troubleshooting 1, "Connection shows Reconnecting, then Offline"; Backup and recovery 6, "The network between the room and the server fails" |
| Staff steps | 1. Go to the laptop. Help it rejoin the network. 2. **Do not** tell the participant to close or reinstall the client. 3. Watch the **unsynced** badge clear. 4. Note the time lost |
| If time ran out while offline | The server finalised the work it held. Later work is still on the laptop; the instructor can add it with a recovery submission (section 9). Source: Troubleshooting 1, "Time ran out while offline" |
| Evidence so far | Tested in development (end-to-end test with a simulated outage). Not drilled with a real network. First drill: controlled test CT-3 |

## 4. The room loses the network

| | |
| --- | --- |
| What the software does | The same as section 3, for everyone at once. Clients resynchronise by themselves when the network returns. Source: Backup and recovery 6 |
| Staff steps | 1. Tell the room to leave the clients open and wait. 2. If the portal still reaches the server, the instructor presses **Pause**; otherwise note the times and grant additional time afterwards. 3. When the network is back, watch **Disconnected** fall and the **unsynced** badges clear. 4. **Resume**. Source: [Examination-day checklist](../EXAM_DAY_CHECKLIST.md) 10; [Invigilator guide](../INVIGILATOR_GUIDE.md) 14 |
| Evidence so far | Tested in development (pause and resume move deadlines, in server tests). Not drilled |

## 5. The server restarts

| | |
| --- | --- |
| What the software does | Sessions, deadlines and saved work are rows in the database, so restarting a server process loses none of them. Clients see failed requests, retry and reconnect; the portal reconnects and reloads. Source: Backup and recovery 6, "API process or container restarts" |
| Staff steps, short restart | Watch for participants who do not come back. Note the times |
| Staff steps, an outage of minutes | A scheduler that starts after deadlines have passed submits those sessions within about a second. To prevent that: 1. Start everything except the scheduler: `docker compose --env-file .env -f infrastructure/deployment/docker-compose.prod.yml up -d db redis api internal admin-web proxy`. 2. **Pause** the examination in the portal. 3. Decide how much time to give back. 4. Start the scheduler: the same command ending in `up -d scheduler`. 5. **Resume**. 6. Record the outage and who decided. Source: Backup and recovery 6, "The whole server host restarts, or the outage lasts minutes" |
| Do not | Restart the API or the database during a pilot unless it is already down ([Examination-day checklist](../EXAM_DAY_CHECKLIST.md) 7) |
| Evidence so far | Tested in development at the level of the application. The deployment has never been run, so the commands above are Implemented but untested. Not drilled |

## 6. The worker is down: participants can still write, save and submit

| | |
| --- | --- |
| What the software does | Compile and run requests are refused with *The compile service is not available right now. Your code has been saved.* They are not queued. **Saving and submitting do not depend on a worker.** Jobs a dead worker had claimed are put back or failed by the scheduler. Evaluation of submitted files waits until a worker is back. Sources: Troubleshooting 1, "Compile or Run"; Troubleshooting 4; Backup and recovery 6, "The execution worker or its VM fails" |
| Staff steps | 1. Announce: keep writing; your code is saved; you can submit. 2. System administrator: **Administration → System status**, then the worker log and its `self-test:` line. 3. Restart the worker on its own host. It runs its self-test again before taking jobs. 4. The instructor decides whether to pause or to carry on without compiling; in a pilot, carrying on is acceptable and is recorded |
| Never | Bring up a worker with another sandbox. In production the server refuses it (`403 WORKER_NOT_ACCEPTED`), and the development runner must not see participants' code in any case. If the self-test fails, the worker stays out |
| Evidence so far | Tested in development: saving and submitting continue while compile requests are refused (server tests; also seen in the load run). A real worker failure on a deployed stack: not drilled |
| Planned drill | Pilot B, at a time agreed with the pilot lead: the system administrator stops the worker for three minutes. Expected: the message above for anyone who compiles; **Autosave** stays Saved; a designated participant saves and the portal shows it; compiling works again after the restart without anyone restarting a client |

`GET /api/v1/health/ready` does **not** turn unready when no worker is connected: it answers 200
with `execution_workers: none-connected`, because saving and submitting still work
(`services/backend/app/api/v1/health.py`; [INSTALLATION.md](../INSTALLATION.md), section 8). Look at
the body, or at **System status**, not only at the status code.

## 7. Redis is down

| | |
| --- | --- |
| What the software does | Requests keep working: rate limits are counted in each API process until Redis is back. Live updates reach only the process that produced them, so the monitoring page lags; results are still fetched by polling. The readiness endpoint answers 503. Sources: Backup and recovery 6, "Redis fails"; Troubleshooting 3 |
| Staff steps | The system administrator restarts Redis. It holds nothing durable. Meanwhile invigilators reload the **Monitor** page from time to time and rely more on walking the room |
| Evidence so far | Tested using mocks or simulation (an in-memory stand-in for Redis). Not drilled |

## 8. The database is lost or damaged

This is the only case that needs a restore.

**During a pilot: stop.** The instructor pauses if the server still answers, the pilot lead ends
the pilot, and the event is recorded as severity 1. Do not restore under pressure in front of
participants. The restore is then done as a drill on a scratch host.

| | |
| --- | --- |
| What a restore does | It returns the server to the moment of the dump. Submissions made after the dump no longer exist and their receipt codes match nothing. Revisions, events, incidents and audit entries after the dump are gone. Deadlines return to their earlier values; later pauses and extensions must be repeated. Everyone signs in again. A client that is still open still holds its code and sends it again. Source: Backup and recovery 7 |
| Steps | Follow [BACKUP_AND_RECOVERY.md](../BACKUP_AND_RECOVERY.md): section 5 for the drill on a scratch host, section 7 if a restore while an examination is open is ever unavoidable. Read the header of `infrastructure/backup/restore.sh` in the revision that is deployed first: the script was being revised when this procedure was written, and where it differs from the guide, the script's own header is what it does |
| After a restore | Run the retention task before returning to service, so that data already due for deletion does not reappear (Backup and recovery 8). Then repeat [SUBMISSION_VERIFICATION_PROCEDURE.md](SUBMISSION_VERIFICATION_PROCEDURE.md) |
| Evidence so far | Implemented but untested: the backup and restore scripts have never been executed. Not drilled. Release gate 12 needs this drill |

Backups around a pilot (Backup and recovery 4; never run so far): from the repository root on the
server host, `./infrastructure/backup/backup.sh <backup directory>` in the hour before the start and
again after the end. Check that a `.sha256` file was written beside each dump and keep both off the
server host. A dump contains everything in the system, including the hidden test cases.

## 9. Work that did not make it into a submission

| | |
| --- | --- |
| What the software does | Code that reaches the server while a session is suspended, awaiting recovery or already ended is stored but quarantined: kept apart and not used automatically. A finalised submission is never edited; an authorised later one replaces it and both are kept. Source: [Instructor guide](../INSTRUCTOR_GUIDE.md) 12 |
| A session finalised by mistake | Instructor: the participant's record, **Reinstate**, with a reason. Only while the examination is running or paused and the participant has time left; otherwise grant additional time first |
| Late or quarantined work | Instructor: the participant's record, **Recovery submission**, **Load stored revisions**, choose a revision for each question, give a **Reason**, **Create recovery submission**. A new receipt is issued; the original is kept and marked superseded |
| Evidence so far | Tested in development (portal end-to-end test of reinstatement and recovery submission). Not drilled |

## Who to call

| Problem | First call | Then |
| --- | --- | --- |
| One participant | Invigilator of the group | Instructor, for time or a new credential |
| The room, or compile and run | Instructor | System administrator |
| Server, database, worker | System administrator | Pilot lead |
| Anything in the stop conditions | Instructor and pilot lead, at once | |

What to collect before asking for help: [TROUBLESHOOTING.md](../TROUBLESHOOTING.md), section 7.
