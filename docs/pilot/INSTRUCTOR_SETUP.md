# Pilot: instructor set-up

How to create a pilot examination, enter its questions, import its roster, issue credentials and
assign staff. For the instructor and the system administrator. Plan:
[PILOT_EXAM_PLAN.md](../PILOT_EXAM_PLAN.md). Reference: [Instructor guide](../INSTRUCTOR_GUIDE.md),
[Administrator guide](../ADMIN_GUIDE.md).

> The steps below were written by reading the portal's source (`apps/admin-web/src/pages/`), the
> server's command line (`services/backend/app/cli.py`) and the guides. They have not been carried
> out on a deployed server. Tick each step as you do it and note anything that differs.

## What the command line can and cannot do

`python -m app.cli` has six commands: `migrate`, `create-admin`, `check-config`,
`export-openapi`, `seed-demo` and `reset-demo`. In the deployed stack they are run inside the API
container:

```sh
docker compose --env-file .env -f infrastructure/deployment/docker-compose.prod.yml exec api python -m app.cli check-config
```

**There is no command that creates an examination, imports a roster, issues credentials or
imports questions.** All four are done in the portal. In particular:

- **Release 0.1.0 has no bulk import of questions.** `seed-demo` is the only code that reads a
  paper file. It reads one fixed file, `practice_exam.json`, only in demonstration mode, and it
  creates accounts with published passwords. It is refused in production and must never be run on
  the pilot server. The pilot papers are therefore typed into the **Questions** tab (step 3).
- The same can be done through the API (`POST /api/v1/exams/{exam_id}/questions`, then
  `POST /api/v1/questions/{question_id}/test-cases`; see
  [API documentation](../API_DOCUMENTATION.md)). No script for this exists. Status: Not implemented.

## 1. System administrator, once

- [ ] `check-config` prints `Environment: production` and
      `This configuration is acceptable for production.`
- [ ] `SECUREC_ALLOWED_EMAIL_DOMAINS` in the server's `.env` contains `example.edu`, or is empty.
      The pilot rosters use that reserved domain; without it every row is refused with *Email is
      outside the institution's approved domains*. The value is read when the API starts, so
      restart the `api` service after changing it. Take `example.edu` out again after the pilots.
- [ ] **Administration → System status**: **Readiness** shows *Ready*. Under **Execution queue**
      every worker shows **State** *Connected*, **Sandbox** `isolate`, **Self-test** *Passed*.
      Anything else: stop. See [PILOT_EXAM_PLAN.md](../PILOT_EXAM_PLAN.md), section 1.
- [ ] **Administration → Users → Create staff account** for the instructor (role Instructor) and
      each invigilator (role Invigilator): **Email**, **Full name**, **Roles**, **Create
      account**. The one-time password is shown once; press **I have noted it** after passing it on.
      Each person changes it at first sign-in.
- [ ] **Administration → Courses → Create course**: **Course code** `PILOT101`, **Name**
      `Programming in C: pilot examinations`, **Semester** `Pilot`. Then **Assign instructor** on
      its row and choose the instructor.
- [ ] **Administration → Institution settings**: the support contact, the contest procedure and the
      address of the pilot privacy notice (it must start with `https://`). The client shows them
      before every examination.

## 2. Create the examination

**Examinations → Create examination.** Values for the three pilots:

| Field | Pilot A | Pilot B | Pilot C |
| --- | --- | --- | --- |
| **Course** | PILOT101 | PILOT101 | PILOT101 |
| **Name** | Pilot A (non-graded) | Pilot B (non-graded) | Pilot C (non-graded) |
| **Duration in minutes** | 30 | 60 | 120 (or 90 without question 6) |
| **Compiler standard** | C17 | C17 | C17 |
| **Scheduled start**, **Scheduled end** | optional; information only | | |
| **Question mode** | Same questions for everyone | same | same |
| **Late entry allowed for (minutes)** | 10 | 10 | 15 |
| **Policy preset** | Standard: warn, suspend on serious events | same | same |
| **Shuffle the order of questions for each student** | not ticked | not ticked | not ticked |
| **Mock examination** | ticked | ticked | ticked |

- [ ] Press **Create examination**. The **Setup** tab opens with the status **Draft**.
- [ ] **Edit details**: set **Maximum marks** to 30, 60 or 100 (80 for the 90-minute Pilot C). A new
      examination starts with 0.

## 3. Enter the questions

The papers are `sample-data/pilot/pilot_a_exam.json`, `pilot_b_exam.json` and `pilot_c_exam.json`.
In the files, line breaks are written as `\n`. To read a paper as plain text, run these from the
repository root on a machine that has the development environment (both were run for this guide):

```powershell
# the question fields
.venv\Scripts\python.exe -c "import json,sys; d=json.load(open(sys.argv[1],encoding='utf-8')); [print(f'--- Q{i} {k} ---', q[k], sep=chr(10)) for i,q in enumerate(d['questions'],1) for k in ('title','marks','body','input_format','output_format','constraints_text','starter_code')]" sample-data\pilot\pilot_a_exam.json

# the test cases
.venv\Scripts\python.exe -c "import json,sys; d=json.load(open(sys.argv[1],encoding='utf-8')); [print(f'--- Q{i} {kind} case {j}: standard input ---', c['stdin'], '--- expected standard output ---', c['expected_stdout'], '--- explanation ---', c.get('explanation',''), sep=chr(10)) for i,q in enumerate(d['questions'],1) for kind in ('samples','hidden') for j,c in enumerate(q[kind],1)]" sample-data\pilot\pilot_a_exam.json
```

The output contains the hidden test cases. Do not print it on a shared printer or leave it on a
shared machine.

For each question, on the **Questions** tab press **Add question**:

| Field in the dialog | Key in the file |
| --- | --- |
| **Title** | `title` |
| **Marks** | `marks` |
| **Statement** | `body` |
| **Input format** | `input_format` |
| **Output format** | `output_format` |
| **Constraints** | `constraints_text` |
| **Starter code** | `starter_code` (replace the text the dialog suggests) |
| **Limits for this question** | leave empty |

Then, on the question's card, **Add test case** once for every case:

| Field in the dialog | Value |
| --- | --- |
| **Kind** | *Sample: students see it and can run it* for `samples`; *Hidden: used for evaluation only* for `hidden` |
| **Output comparison** | *Ignore differences in whitespace* |
| **Standard input** | `stdin`, ending with a line break as printed |
| **Expected standard output** | `expected_stdout` |
| **CPU time limit**, **Memory limit** | leave empty |
| **Weight** | 1 |
| **Explanation** | `explanation`, for samples that have one |

Number of forms: Pilot A, 3 questions and 21 test cases; Pilot B, 4 and 28; Pilot C, 6 and 42.
Every question has 2 sample and 5 hidden cases.

- [ ] Each card reads, for example, *10 marks · 2 sample cases · 5 hidden cases*.
- [ ] Some inputs of Pilot B question 3 begin with spaces on purpose. Check they survived.
- [ ] **A second person reads every test case back** from the **Questions** tab against the file.
      Nothing in the system compares what was typed with the file.
- [ ] The check during the pilot is the reference answer described in
      [PILOT_EXAM_PLAN.md](../PILOT_EXAM_PLAN.md), section 8: one staff member types the reference
      solution of question 1 (`sample-data/pilot/reference_solutions/`); **Run sample tests** passes
      both samples, and after the end **Submissions** shows 7/7 tests for that file.

Questions cannot be copied from one examination to another. A rehearsal examination needs its
questions typed again.

## 4. Import the roster

- [ ] **Roster** tab, **Import a roster**, **Roster file**: choose `roster_pilot_a.csv`
      (`roster_pilot_b.csv`, `roster_pilot_c.csv`) from `sample-data/pilot/`.
- [ ] The **Preview** shows:

| | Rows | Valid | With errors | Groups |
| --- | --- | --- | --- | --- |
| Pilot A | 10 | 10 | 0 | A1 |
| Pilot B | 30 | 30 | 0 | B1, B2 |
| Pilot C | 100 | 100 | 0 | C1, C2, C3, C4 |

- [ ] The notice says **The file is valid**. Press **Import 10 students** (30, 100).
- [ ] The **Students** table shows **Extra time** *10 min* for PB015 and PB030, *15 min* for PC025,
      PC050, PC075 and PC100, and nothing for anyone else.

If the notice says **The file cannot be imported**, read the **Problems** column. *Email is outside
the institution's approved domains* means step 1 was missed. Roll numbers and emails are unique
across the whole server; the pilot identities (PA, PB, PC followed by three digits) are not meant to
exist there already.

## 5. Check the policy

**Policy** tab. Read, and change nothing unless the pilot lead has recorded a reason:

- [ ] **Preset** Standard. **Warnings before suspension** 2. **Displays allowed** 1.
- [ ] **Connectivity**: *Strict: editing needs a live connection*.
- [ ] **Allow students to resume on the same device without approval**: not ticked.
- [ ] **Record the name of the application that took focus**: as stated in the pilot privacy notice.
- [ ] **Retention**: enter the periods approved for pilot data in **Keep submissions for (days)** and
      **Keep monitoring and incident data for (days)**, then **Save policy**.

## 6. Assign staff

Import the roster first: the groups in the dialog come from it. **Staff** tab, **Assign staff**,
**Duty** *Invigilator*, type in **Find a staff account**, choose the **Staff member**, then:

| | **Limit to one group** | **May authorise recovery** | **May finalise a session** |
| --- | --- | --- | --- |
| Pilot A, invigilator 1 | no | ticked | as the pilot lead decides |
| Pilot A, invigilator 2 | no | not ticked | not ticked |
| Pilots B and C, one invigilator for each group | that group | ticked | not ticked |
| Pilots B and C, one invigilator for the whole examination | no | ticked | as the pilot lead decides |

- [ ] Press **Assign** for each. Each invigilator signs in and confirms they see the **Monitor** tab,
      and that a group-limited invigilator sees the notice **You are assigned to one group**.

## 7. Credentials and publication (the day before)

- [ ] **Roster** tab, **Issue missing credentials**, confirm with **Issue**. The dialog **10
      credentials issued** (30, 100) lists them. Press **Download as CSV**: the credentials cannot
      be shown again. The file is named after the examination, for example
      `Pilot-A-non-graded-credentials-<date>-<time>.csv`, with the columns `roll_number`, `name`,
      `email`, `credential`.
- [ ] Print one slip for each row: roll number and credential, nothing else. Keep the file and the
      slips locked away. Delete the file and destroy unused slips after the pilot. Never commit it.
- [ ] The **Credential** column shows **Issued** for every student.
- [ ] **Setup** tab, **Lifecycle**, **Publish**, confirm with **Publish examination**. The status
      becomes **Published** and the **Access code** is shown. Do not share it before the day.

A credential is bound to the first installation that uses it. A participant who moves to a spare
machine needs **New credential** on their row.

## 8. On the day

- [ ] When the invigilators report everyone present in the waiting room: **Setup**, **Lifecycle**,
      **Start**, confirm with **Start examination**. Note the time.
- [ ] Do not press **End**. Each session ends at its own deadline, and the server ends the
      examination by itself when nobody is still writing. Sessions with extra time keep it open
      until they finish.
- [ ] **Pause** only for a problem that affects the whole room. Grant extra time on **Extensions and
      exceptions** for a participant who lost time through a fault.
- [ ] Afterwards: [SUBMISSION_VERIFICATION_PROCEDURE.md](SUBMISSION_VERIFICATION_PROCEDURE.md).

## Checking the data before use

```powershell
.venv\Scripts\python.exe scripts\pilot\verify_pilot_data.py
```

It compiles every reference solution with the development compiler, runs it against every test
case, checks the starter programs and checks the rosters against the importer's rules. It runs
programs on the machine without isolation, so run it only on the repository's own files. A pass
says the data is consistent. It says nothing about the deployed server, GCC or the sandbox.
