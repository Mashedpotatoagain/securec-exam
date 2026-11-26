# Pilot: submission verification procedure

Done by the instructor on the day after a pilot, with a second person as witness. It answers four
questions: does every participant who started have exactly one finalised submission; does each
receipt match the server; is the submitted code what the participant last saw; do the exports open.

> This procedure has not been carried out. All result fields are empty. A mismatch is a finding:
> record it on an [incident report](INCIDENT_REPORT_TEMPLATE.md) (severity 1 if work is missing,
> otherwise 2) and change nothing in the data to make the numbers agree.

Pilot: ____  Examination: ______  Date of pilot: ______  Verified on: ______

Instructor: ______  Witness: ______

## What you need

- The seat sheet (seat number and synthetic roll number of everyone who was present).
- The slips handed in at the end, each with the receipt code the participant wrote on it.
- The controlled-test cards, with the receipt code, size and checksum the participant noted (CT-6a).
- The invigilators' checklists and any incident reports.
- A machine on which downloads are stored where the institution keeps examination scripts. The
  identities are synthetic, but treat the exports as you will treat real ones.

## 1. Before you start

- [ ] The examination's status is **Ended**. Sessions with extra time have finished.
- [ ] On the **Monitor** tab no session is shown as Writing, Disconnected, Suspended or Awaiting
      recovery, and no row has an **unsynced** badge.
- [ ] On the **Submissions** tab every non-empty file shows its test results (for example
      *5/7 tests*). If not, a worker the server accepts is not connected: wait, and tell the system
      administrator. Empty files are not evaluated.

## 2. Counts

| | From | Number |
| --- | --- | --- |
| a. Participants who were present and started | seat sheet | |
| b. **Registered** | Monitor counters | |
| c. **Not joined** (unused identities) | Monitor counters | |
| d. **Submitted** | Monitor counters | |
| e. **Auto-submitted** | Monitor counters | |
| f. **Auto-finalised** | Monitor counters | |
| g. **Expired** (joined but never started) | Monitor counters | |

- [ ] d + e + f = a. Difference: ____, explained by: ______
- [ ] f is 0, or each case is explained by a staff action or a controlled test: ______

As the code stands, a client that is connected when time runs out sends its own final submission,
and the server records it as **Submitted by student**. So **Auto-submitted** counts only sessions
the server had to finalise by itself, for example a laptop that was offline at the deadline. A low
number in row e does not mean that everyone pressed **Final submit**
([plan](../PILOT_EXAM_PLAN.md), note on CT-6b).

## 3. Exactly one finalised submission each

- [ ] On the **Submissions** tab set **Group** to *Every group* (the summaries cover only the chosen
      group otherwise) and download **Summary (CSV)** and **Summary (XLSX)**.
- [ ] The summary has one row for each submitted file. Every roll number in row a of section 2
      appears with exactly one `submission_id` and exactly as many rows as the paper has questions
      (Pilot A 3, Pilot B 4, Pilot C 6).
- [ ] No roll number appears that is not on the seat sheet.
- [ ] Tick **Include superseded submissions** in the table. Number of superseded submissions: ____.
      Each one is explained by a **Reinstate** or a **Recovery submission** in the **Audit** tab: ______

In a spreadsheet: sort by `roll_number` and count. With the development environment, this command
lists every roll number that does not have one submission and the expected number of files (it was
tried on a made-up file with the export's column names, not on a real export):

```powershell
.venv\Scripts\python.exe -c "import csv,sys,collections; rows=list(csv.DictReader(open(sys.argv[1],encoding='utf-8-sig',newline=''))); subs=collections.defaultdict(set); files=collections.Counter(); [(subs[r['roll_number']].add(r['submission_id']), files.update([r['roll_number']])) for r in rows]; print(len(subs),'roll numbers,',len(rows),'files'); [print('CHECK',k,len(v),'submissions,',files[k],'files') for k,v in sorted(subs.items()) if len(v)!=1 or files[k]!=int(sys.argv[2])]" summary.csv 3
```

The last argument is the number of questions.

| | Number |
| --- | --- |
| Roll numbers with exactly one current submission | |
| Roll numbers with none | |
| Roll numbers with more than one | |

## 4. Receipts

- [ ] For every slip handed in: the receipt code on the slip equals `receipt_code` in the summary
      for that roll number.
- [ ] For every controlled-test card (CT-6a): the size of Q1 equals `size_bytes`, and the checksum
      the participant noted equals the first 16 characters of `sha256`.
- [ ] The time on the receipt, where noted, agrees with `submitted_at` (the summary is in UTC).

| | Number |
| --- | --- |
| Slips handed in | |
| Receipt codes that match | |
| Receipt codes that do not match, or slips without a code | |

A participant whose submission was replaced by a recovery submission holds the earlier receipt; it
is found under **Include superseded submissions**.

## 5. The code is what the participant last saw

No participant can export their own code, so this is checked in four ways.

- [ ] **Markers.** For each designated test participant, **View code and mark** on their row: the
      comments they typed during the tests (for example `/* CT-4c */`) are in the submitted file.
- [ ] **Reference answer.** The staff member's Q1 file is the reference solution they typed, and
      shows 7/7 tests.
- [ ] **Sample of participants.** Before leaving, or by appointment, volunteers look at their own
      submitted file on the instructor's screen and say whether it is their final code. Pilot A:
      everyone who agrees. Pilot B: at least 6, three from each group. Pilot C: at least 12, three
      from each group. Each view is recorded in the audit log; that is intended.
- [ ] **Nothing newer was left out.** For every session that was offline, awaiting recovery or
      suspended near its end (from the invigilators' notes), open the record, **Code**, tick
      **Include quarantined revisions**: no stored revision is newer than the submitted file. If one
      is, the instructor decides on a **Recovery submission** and records the decision.
- [ ] Rows where `revision_verified` is false (badge **Not verified**: saved offline or recovered):
      ____. Each is explained: ______

| | Number |
| --- | --- |
| Files compared with what the participant saw | |
| Confirmed as the participant's final code | |
| Not confirmed | |

## 6. The exports open

- [ ] Download **All submissions (ZIP)**, one **Group … (ZIP)**, one **Student ZIP**, one
      **Download source**, and **Incident report (CSV)**.
- [ ] The ZIP opens. Its layout is `PILOT101_<examination>/Group_<group>/<roll number>/Q1.c …`, with
      a `submission.json` beside each participant's files and `submission_manifest.csv` and
      `submission_summary.xlsx` at the top.
- [ ] The number of participant folders equals the number in section 3. Each folder holds one file
      for each question; an unanswered question is an empty file.
- [ ] For three files chosen by the witness, the SHA-256 of the extracted file equals `sha256` in
      `submission.json` and in the summary:
      `Get-FileHash -Algorithm SHA256 .\Q1.c`
- [ ] The CSV files open in a spreadsheet with all columns in place; the XLSX opens.
- [ ] The incident report lists the incidents of the controlled tests with their category,
      confidence and action.
- [ ] The **Audit** tab has an entry for each download made here, with the instructor's name.

| File | Opens | Checked by |
| --- | --- | --- |
| All submissions (ZIP) | | |
| Group ZIP | | |
| Student ZIP | | |
| Summary (CSV) | | |
| Summary (XLSX) | | |
| Incident report (CSV) | | |

## 7. Close

- [ ] **Incidents** tab, **Only incidents awaiting a decision**: none left, or listed here: ______
- [ ] The **Audit** tab shows no view of code that nobody can account for.
- [ ] The credentials file is deleted and unused slips are destroyed.
- [ ] Exports are stored at: ______ and will be deleted on: ______ (pilot retention period).
- [ ] The system administrator has taken a backup after the pilot and stored the server and worker
      logs for the pilot period.

## Result

| Question | Answer | Incident reports |
| --- | --- | --- |
| Every participant who started has exactly one finalised submission | | |
| Every receipt matches | | |
| The submitted code is what participants last saw, in every case checked | | |
| Every export opens and its checksums agree | | |

Instructor: ______  Witness: ______  Date: ______
