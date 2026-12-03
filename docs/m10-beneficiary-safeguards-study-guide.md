# Module 10 (Beneficiary Distribution): Safeguards Study Guide

A guide to every change made to Module 10 for the defense, what problem each
one solves, how it works, how to show it, and what the panel may ask.

---

## 1. The story in one minute

**Before:** a family could receive goods once per *delivery*. If two
deliveries arrived on the same day, the same family could claim twice. Staff
saw technical words ("void", "override") that non-technical barangay workers
did not understand. A weak signal could save the same release twice. Anyone
could verify a family with one tap, without saying what they checked.

**After:** every family can receive goods **once per day** (Philippine
time), no matter how many deliveries arrive. A second release needs a
**reason and a photo**. Staff see plain words: **"Cancel this release"** and
**"Give again"**. Every save carries a hidden id so a retry **never records
twice**. Verifying needs **two confirmed checks**. Families who need **extra
care** (seniors, PWDs, pregnant or nursing mothers, small children) are
served first. CSWS gets **plain warnings** when something looks wrong.

**One sentence for the panel:**
> "We made it hard to give goods to the same family twice by mistake or on
> purpose, easy for barangay staff to understand, and fair to the families
> who need help most."

---

## 2. Words to know (plain meaning)

| Word on screen | What it means | Old word |
|---|---|---|
| Release | One handover of goods to one family, with a number like RL-2026-000512 | (same) |
| Cancel this release | Undo a release made by mistake, only on the same day; the goods go back to the stock | Void |
| Give again | A second release to the same family on the same day, allowed only with a reason and a photo | Override |
| Verify | The barangay confirms the family is real and lives there | (same) |
| Walk-in | A family not on the list, registered on the spot at the distribution | (same) |
| Extra care | The family has seniors (60+), persons with disability, pregnant or nursing mothers, or children under 5 | new |
| Family pack | What each family gets (e.g. 5 kg rice, 4 cans) | (same) |
| Bigger pack | A larger pack for families of N people or more | new |
| Held for next round | Leftover goods the barangay keeps for a later distribution | (same) |
| Hold deadline | The last day held leftovers may be kept before they must go back to CSWS | new |

Technical names stayed the same inside the system (`void`, `override_reason`)
so other modules and old data keep working. **Only the words people see
changed.**

---

## 3. All changes, one by one

Each change has: **What**, **Why** (the risk it removes), **How it works**,
**How to show it**, and **Possible panel question**.

### 3.1 Plain wording: "Cancel this release" and "Give again"

- **What:** every screen and server message now uses plain words. The
  cancel dialog has "Cancel this release" and "Keep it" (not two buttons
  that both say "Cancel"). The report says "Given again 1 · Cancelled 1".
  "Given to a proxy" became "Received for the family".
- **Why:** barangay workers are not IT staff. A word they do not understand
  leads to wrong actions.
- **How it works:** only the labels changed; the database and API names
  stayed, so no other module broke.
- **Show it:** open a distribution, find a release made today, tap
  **Cancel this release**.
- **Panel may ask:** *"Why not rename it in the database too?"*
  Answer: renaming stored data risks breaking reports and other modules for
  no benefit to the user; users never see those names.

### 3.2 One release per family per day

- **What:** a family can receive goods once per Philippine calendar day,
  across all deliveries.
- **Why:** before, two deliveries on one day meant a family could claim
  twice. The user chose "per day" as the rule.
- **How it works (three layers):**
  1. **The app** warns: "Already received goods today…".
  2. **The server** checks the family's releases for today and refuses
     (409) without a reason.
  3. **The database** has a unique rule on (family, day) for normal
     releases. Even if two staff phones press Save at the same second, the
     database accepts only one. The server also locks the distribution and
     the family row while saving, so stock can never go below zero.
- **Philippine day:** the day is counted in UTC+8, so a release at 11 PM
  and one at 1 AM are on different days, as people expect.
- **Show it:** give goods to a family, then try again for the same family.
- **Panel may ask:** *"What if the family really needs more, like a family
  of 12?"* Answer: use **Give again** with a reason and a photo. It is
  allowed, but recorded, and shows in the CSWS report.
- *"What about two staff at the same moment?"* Answer: the database's unique
  rule and row locks; we have an automated test that fires two requests at
  the same instant on a real PostgreSQL database (it runs in GitHub CI).

### 3.3 "Give again" needs a reason and a photo

- **What:** a second release on the same day asks for a **reason** and a
  **photo of the person receiving**.
- **Why:** makes abuse visible and checkable. A reason alone is easy to
  fake; a photo is evidence.
- **Show it:** after the warning, the dialog "This family already received
  goods today" asks for "Reason for giving again". At the signature step the
  photo field says "(needed)". Saving without it shows "Take a photo of the
  person receiving. It is needed when giving again."

### 3.4 "Someone else" receiving needs a photo

- **What:** if neither the family head nor a listed claimant receives the
  goods, a photo of the receiver is required.
- **Why:** proxies are the most common way goods go to the wrong person.

### 3.5 Cancel a release (same day only)

- **What:** a mistaken release can be cancelled **only on the same day**,
  with a reason. The goods go back to "left". The family gets a text.
- **Why:** mistakes happen, but cancelling old releases would let someone
  hide what was given out.
- **Show it:** release list → **Cancel this release** → reason → the tile
  shows "Cancelled: reason" with a line through it.

### 3.6 Weak signal never records twice ("client_ref")

- **What:** every release and walk-in carries a hidden random id. If the
  signal drops after pressing Save, the screen says *"Tap Save again when
  the signal is back. It will not be recorded twice."*
- **Why:** evacuation centers have poor signal. Without this, pressing Save
  again could give a family two releases and lower the stock twice.
- **How it works:** the server remembers the id. A second request with the
  same id returns the release already saved instead of making a new one.
  For a walk-in without a phone, the retry gives a **new PIN** (the first
  answer never reached the phone).
- **Panel may ask:** *"Is it fully offline?"* Answer: no. It is safe
  retrying, not offline mode. Full offline sync is future work.

### 3.7 Verifying a family needs two checks

- **What:** **Verify** opens a dialog with two boxes, both required:
  - "I saw a valid ID, or a barangay official knows them"
  - "They live in this barangay and were affected"
- **Why:** one tap gave no accountability. Now the audit log records what
  the staff member confirmed.
- **Where:** Beneficiaries → a Pending family → Verify; the release flow's
  "not checked yet" step; the walk-in form.

### 3.8 Walk-in families

- **What:** the walk-in form needs **an ID photo or the reason there is
  none** (e.g. "ID lost in the flood"), the two checks, an optional **ID
  number**, and the extra-care counts.
- **Why:** walk-ins skip the normal checking, so they are the easiest place
  to add fake families. CSWS now sees every walk-in, and any without ID, in
  the report.

### 3.9 Extra care: served first

- **What:** registration and walk-in ask how many seniors (60+), persons
  with disability, pregnant or nursing mothers, and children under 5.
  These families:
  - appear **first** when staff search,
  - show an **"Extra care: 2 seniors · 1 with disability"** tag,
  - appear first in "Verified families who did not receive",
  - are counted in the report ("N families served needed extra care").
- **Why:** follows DSWD's DAFAC practice of prioritising vulnerable
  groups.
- **Rule:** a count can never be more than the people in the family (the
  form, the server and the database all check this).

### 3.10 Bigger pack for big families

- **What:** in Family pack → Edit, turn on **"Bigger pack for big
  families"**, set "families of 8 or more", and set bigger amounts.
- **Why:** a family of 10 and a family of 2 getting the same pack is unfair,
  and it was the main reason staff used "override".
- **How it works:** the server works out each family's pack. The release
  flow fills it in and shows "Big family: the bigger pack is filled in."

### 3.11 Smarter duplicate detection, with the reason shown

- **What:** a new family is checked, in this order, for:
  1. **Same ID number** (anywhere in the same disaster)
  2. **Same phone number** (another report of the same disaster)
  3. In the same barangay: **same name**, **same name in another sitio**,
     **similar name** (e.g. "Ma. Cruz" vs "Maria Cruz")
  4. **The family head is a claimant of another family**, or **a claimant
     is the head of another family**
- The screen says **why**: "Possible duplicate: Same phone number…".
- **Why:** before, only exact names were caught, and relatives with the
  same surname were wrongly flagged.
- **How "similar name" avoids relatives:** first names are compared on
  their own (equal, a short form like "Ma." for "Maria", or very close
  spelling). "Dan Dela Cruz" and "Ana Dela Cruz" are **not** flagged.
- **ID number privacy:** only a scrambled code (HMAC) of the ID number is
  stored, never the number itself. It can match, but cannot be read back.

### 3.12 Distribution report: plain warnings

- **What:** warnings at the top of the report, in plain sentences:
  - "5 of 12 families served were registered on the spot (walk-ins)…" (4 or
    more and over 25%)
  - "2 walk-ins had no ID photo."
  - "4 of 20 releases were cancelled." (3 or more and over 10%)
  - "2 families got goods a second time the same day (with a reason)."
  - "45 families are registered but the report says 40 were affected."
- Plus a **walk-in list** (with any no-ID reason) and the counts
  "Given again" and "Cancelled".
- **Why:** CSWS reviewers do not have time to read every row. Warnings
  point them to what needs a closer look.

### 3.13 Leftovers: hold deadline and "Send back"

- **What:** when CSWS accepts a report with leftovers "Held for next round",
  a **deadline** is set (14 days by default). The report shows "Leftovers
  are held until Dec 17". After the deadline, **Resume** is hidden and the
  barangay must send them back. A new button, **"Send leftovers back to
  CSWS"**, works at any time.
- **Why:** goods (especially food) should not sit in a barangay hall
  forever. We do not track expiry dates per item, so the deadline is the
  safeguard.
- **CSWS dashboard** warns when a barangay kept leftovers past the deadline.

### 3.14 Complaints: age and release link

- **What:** CSWS sees how many days a complaint has been open, and
  **"Waiting too long: please answer soon"** after 7 days. A family can say
  which release the problem is about ("Which release?" in Report a problem).
- **Dashboard warnings:** overdue complaints, overdue held leftovers, and
  reports with more families than affected.

### 3.15 Text messages (SMS)

- **What:** families with a phone get a text when they register, are
  verified or rejected, receive goods, a release is cancelled, or CSWS
  answers their complaint.
- **How it works:** texts are saved in an outbox first, then sent **after**
  the action is saved, in the background, so a slow SMS service never slows
  down the staff. Failed texts are retried up to 3 times by the scheduled
  clean-up. The phone number and text are **never written to logs**.
- **Setting:** `SMS_PROVIDER=off` (default), `semaphore` (real SMS), or
  `log` (testing). Semaphore is a Philippine SMS gateway.

### 3.16 Rate limits stored in the database

- **What:** the public status page limits wrong attempts: 5 per reference
  per connection in 15 minutes, 20 per connection in 15 minutes, 30 per
  reference per hour. Registrations: 20 per connection per hour.
- **Why:** stops someone guessing reference numbers and PINs. Kept in the
  database (not memory) so limits survive a restart and work if there is
  more than one server.

### 3.17 Old records are anonymised (Data Privacy Act)

- **What:** 5 years after a disaster's list is closed, names become
  "Removed", phone, PIN and ID code are cleared, claimant names and
  complaint notes are removed, texts are deleted, and signature and photo
  files are deleted. **Counts stay** (families served, items given), so
  reports still add up.
- **Why:** RA 10173 says keep personal data only as long as needed.
- **Setting:** `BENEFICIARY_RECORD_RETENTION_DAYS` (default 1825 = 5 years).

### 3.18 Public "My relief status" page (earlier in this round)

- **Scan my family QR:** fills in the reference number; the family still
  types their phone or PIN (a QR alone must not open someone's record).
- **Relationship dropdown** for claimants (Wife, Son, … Other relative).
- **Family size** 1 to 50 (digits only).
- **Report a problem** can point to one of the family's releases.

### 3.19 Reliability fix found during testing

- **What:** a public upload (the ID photo) runs some clean-up jobs first.
  If one job failed, the upload failed too ("Internal server error"). Now
  each job runs separately; a failing job is logged and skipped. Slow jobs
  (sending texts, anonymising) only run in the scheduled clean-up, never
  while a family is waiting.
- **Lesson for the panel:** one optional task should never block the main
  task a user is doing.

---

## 4. Database change (migration)

- File: `backend/app/alembic/versions/d5f7a9c1e3b6_beneficiary_safeguards.py`
- Adds the new columns (extra care, ID code, no-ID reason, release day, save
  id, hold deadline, bigger pack), the SMS outbox table and the rate-limit
  table, and replaces "once per delivery" with "once per family per day".
- Old data: every past release gets its Philippine day. If old data already
  has two releases to one family on one day, the later one is marked "Given
  again (before the once-a-day rule)". **Nothing is deleted.**
- Runs as one transaction: if any step fails, nothing changes.
- **Must be applied before the new backend runs:**
  `..\..\venv\Scripts\python.exe -m alembic upgrade head` (from
  `backend/app`), then `alembic current` should show `d5f7a9c1e3b6 (head)`.

---

## 5. How to test

### 5.1 Automated tests (show these numbers to the panel)

```
cd backend/app
..\..\venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
..\..\venv\Scripts\python.exe -m pytest tests/m10_beneficiary_distribution -q -p no:cacheprovider

cd mobile
flutter analyze
flutter test
```

Latest results:
- Full backend suite: **761 passed**, 15 skipped (the skipped ones need a
  real PostgreSQL database and run in GitHub CI).
- Module 10 backend: **139 passed**, 5 skipped, including the new
  `test_beneficiary_safeguards.py` (once a day, photo rules, retries,
  bigger pack, extra care first, verify checks, walk-in rules, duplicates,
  rate limits, texts, complaint link, hold deadline, warnings,
  anonymisation, clean-up isolation).
- Flutter: **analyze clean**, **399 passed**, including the new
  `safeguards_test.dart` and updated release flow tests.
- `test_beneficiary_concurrency.py`: two staff at the same instant on real
  PostgreSQL (CI only).

### 5.2 Live demo script (about 10 minutes)

Log in as the **Barangay Receiving Representative**.

1. **Bigger pack.** Open a distribution → Family pack → Edit → turn on
   "Bigger pack for big families" → 8 → Rice 10 → Save. Point out "Families
   of 8 or more get: …".
2. **Extra care first.** Tap "Find a family by name", search a surname.
   Families with the "Extra care" tag are on top.
3. **Normal release.** Pick a big family → "Big family: the bigger pack is
   filled in" → receiver → items → sign → Save → release number.
4. **Once a day.** Find the same family again → "Already received goods
   today…" → Next → the dialog needs a reason → then the photo is
   "(needed)" → save with a photo.
5. **Cancel.** In "Goods given out", tap **Cancel this release** on one,
   give a reason → "Cancelled: reason"; stock goes back up.
6. **Verify with two checks.** Beneficiaries → a Pending family → Verify →
   the button stays off until both boxes are ticked.
7. **Duplicate reason.** Show a flagged family: "Possible duplicate: Same
   phone number…".
8. **Walk-in.** Register a walk-in with no ID photo: the form asks why.
   Without the two checks it refuses.
9. **Report.** Open Distribution report → warnings at the top, walk-in list,
   "Given again 1 · Cancelled 1".

Log in as **CSWS Main Office**:

10. Accept a report with "Held for next round" → the hold deadline appears.
11. Dashboard → Families section → warnings for overdue items; Complaints
    shows days open and the release it is about.

On the **public page** (no login):

12. My relief status → **Scan my family QR** → reference filled in → type
    the phone → status → **Report a problem** → "Which release?".

### 5.3 What to check if something fails in the demo

- "Internal server error" on many actions: the migration was not applied
  (section 4).
- No texts arrive: `SMS_PROVIDER` is `off` by default (this is expected).
- "Take a photo of the person receiving": this is the rule, not a bug.

---

## 6. Honest limits (say these before the panel finds them)

- **Not fully offline.** Retrying is safe, but staff need some signal to
  save. Offline sync is future work.
- **No expiry date per item.** The hold deadline is the safeguard instead.
- **Login and guest-donation attempt counters (Module 1) are still in
  memory**, not the database like Module 10's.
- **SMS needs a paid gateway account** (Semaphore) to send real texts.
- **Similar-name matching can still miss** very different spellings; the
  ID number and phone checks cover most of those cases.

---

## 7. Likely panel questions (practice answers)

1. **How do you stop a family from claiming twice?**
   Once-a-day rule checked by the app, the server and a unique rule in the
   database, plus row locks for simultaneous saves. A second release needs a
   reason and a photo and shows in the CSWS report.

2. **What if the barangay staff is the one cheating?**
   Every release, cancel, give-again and verify is recorded with the staff
   name (audit log). Cancelling is only allowed on the same day. CSWS sees
   warnings for many walk-ins, many cancellations, give-agains and more
   families than affected. Families get a text for every release, so a
   release they did not receive is noticed and they can report it to CSWS
   directly, not to the barangay.

3. **Why per day and not per delivery?**
   Per delivery let a family claim twice when two deliveries arrived the
   same day. Per day is simple for staff to understand and matches how
   relief is handed out on the ground.

4. **How do you protect personal data?**
   Only the barangay and CSWS see names. Donors and the public see counts
   only. ID numbers are stored only as a scrambled code. ID photos are
   deleted after the list closes. Everything personal is anonymised after
   5 years. Phone numbers and texts are never written to logs.

5. **What happens on a bad connection?**
   Each save has a hidden id. Saving again returns what was already saved,
   so nothing is recorded twice.

6. **How do you prioritise vulnerable families?**
   Extra-care counts at registration; those families appear first in the
   search and the "not yet served" list, and the report counts them.

7. **How did you test two people at the same moment?**
   An automated test sends two requests at the same instant to a real
   PostgreSQL database in GitHub CI, for the last sack of rice and for one
   family on two deliveries. Exactly one succeeds.

8. **Why did you keep "void" in the code?**
   Changing stored names risks breaking reports and other modules; users
   never see them. The screen words are what matter for usability.
