# NexaAid — Team Progress Log

## Castillo — Foundation (3.1 + 3.2)

**Status:** Done, merged to develop
**Last updated:** Sep 3, 2026

- Neon Postgres connected (pooled + direct URLs configured)
- Real schema discovered mid-build — DB already had full production tables,
  models rewritten to match (User: user_id/password_hash, normalized Role
  via role_id, not an enum) 
- Alembic baselined safely (schema-drop near-miss caught before running)
- core/auth.py: JWT login, password hashing, require_role() dependency
- /health, /health/secure, throwaway /token all tested working end-to-end
- Test admin: testadmin@gmail.com / testpass123 (role: admin) — usable by
  anyone needing a logged-in user before real registration exists

**For the team:** see note below on real column names + role table before
building anything that touches `users`.

---

## Castillo — Donation expiry, delivery filters, delivery trips (Oct 9)

**Status:** Built and tested on a branch, waiting for team review before merge
**Last updated:** Oct 9, 2026

Three additions to the spec, agreed by the team on Oct 9. None of them are
in the manuscript, so present them as improvements found during testing.

**1. Donations that never arrive now end (Expired / Cancelled).**
A pending donation used to stay Pending forever (manuscript 3.2 never closes
it). Now: Drop Off expires 14 days after it was submitted; Door to Door 7 days
after the preferred pickup time. Donors get a reminder 3 days before. Donors
can cancel while it is still waiting (guests prove it with their phone
number); CSWS can cancel for them, and can **Reopen** an expired one when
the donor arrives late (UC-CM1 alt 2a). Nothing is deleted: the row keeps
`closed_at`, `close_reason`, `closed_by_user_id` (NULL = the system).
Received goods and inventory are never touched.
- Rules: `services/donation_expiry.py`. Endpoints: `api/v1/donation_lifecycle_routes.py`
  (`GET /donations/expiry-rules`, `POST /donations/entries/{ref}/cancel`,
  `/reinstate`, `POST /donations/expiry/run`).
- No scheduler needed: pending lists and dashboards run the check when they
  load. Optional daily cron: `POST /donations/expiry/run` with header
  `X-Cron-Token: <DONATION_CRON_TOKEN>`.
- `.env` (optional): `DONATION_DROPOFF_DAYS=14`, `DONATION_PICKUP_GRACE_DAYS=7`,
  `DONATION_REMINDER_DAYS=3`, `DONATION_CRON_TOKEN=...`

**2. Deliveries screen: sorting, filtering, stock messages.**
`GET /deliveries/` gains `sort` (newest, oldest, date_soonest, date_latest,
status), `date_from`/`date_to`, `q` (barangay, item or delivery no.),
`trip_id`, and several statuses at once. Each delivery now carries readable
names (`destination_barangay_name`, `report_label`, `item_name`).
`GET /deliveries/counts` feeds the filter chips. Stock errors name the item:
"No more stock of Rice for this report." / "Only 50 kg of Rice left...".

**3. Trips: several reports on one truck.** (3 Banilad reports + 2 nearby
barangays in one go.) A trip groups ordinary deliveries; each still has one
report and one barangay, so stock per report, the barangay's own receipt
(UC-B1 alt 3a) and fulfillment per report work exactly as before.
Prepare (stock taken all-or-nothing) → Start → Arrived at each stop →
barangay confirms (one tap for all of theirs) → Completed automatically.
Undo is allowed only while still preparing (stock goes back).
No route optimisation (Limitation 6). Endpoints: `api/v1/trips.py`.
DRRMO transport requests are still per delivery; per-trip requests are a
later step (would make `logistics_requests.delivery_id` nullable).

**Schema (2 migrations, both additive, upgrade/downgrade tested on Postgres):**
- `5e1b8c3d9f20` physical_donations: statuses `Expired`, `Cancelled`; columns
  `expires_at`, `reminder_sent_at`, `closed_at`, `close_reason`,
  `closed_by_user_id`. Existing Pending rows get a deadline at least 7 days
  after the migration runs, so nothing expires on deploy day.
- `7a2c4e6b8d10` new table `delivery_trips`; deliveries get nullable
  `trip_id` and `stop_order`.

**Who should check what:**
- **Hoyohoy** (donations 3.5): `donation_routes.py` now sets `expires_at` on
  create and shows the deadline; entry/batch status knows Expired/Cancelled.
  `/donations/records` hides closed entries unless `status=` or
  `include_closed=true`. Run `test_donation_*`.
- **Mariquit** (deliveries 3.10): `create_delivery` stock check moved to
  `services/delivery_stock.py` (same 409, clearer message);
  `advance_delivery` logic moved into `move_to_next_status()` (trips reuse it);
  `_receive_line` explains how to reopen an expired donation. Run
  `test_deliveries.py`, `test_delivery_lines.py`, `test_delivery_trips.py`.
- **Fernandez** (dashboard 3.13): `/dashboard/csws-main` adds
  `due_soon_donations`, `expired_donations`, `cancelled_donations` (existing
  fields unchanged). New statuses `Expired` and `Completed` have colors in
  `design/status.dart`.

**Test before merging:** `pytest` (new: `test_donation_expiry.py`,
`test_delivery_trips.py`), `TEST_POSTGRES_URL=... pytest
tests/test_models_match_migrations.py`, then `flutter analyze` (could not be
run in my environment). Migrations go to Neon only after review.

---

## Daniel — Door to Door pickup days, Disaster Unit pickup map, DRRMO support (Oct 10 notes)

**Status:** Built and tested on branch `daniel/pickup-days-map-logistics` (from `copy-develop`), waiting for team review
**Last updated:** Oct 10, 2026

**1. Donors choose pickup days, not one date and time.** Door to Door now
opens a pop-out with day buttons (M / T / W / Th / F, Sa and Su crossed out
while CSWS does not pick up then) and the note "Pickup hours are 9:00 AM to
5:00 PM". Stored in `physical_donations.pickup_days` ("1,3,5", 1 = Monday).
Old entries keep `preferred_pickup_at`. Pickup hours default to 9 AM - 5 PM
(`PICKUP_START_HOUR=9`). Expiry for a days-only pickup: 14 days after it was
submitted (`DONATION_PICKUP_WINDOW_DAYS`).

**2. Pickup map for the CSWS Disaster Unit** (new "Pickup map" tab; Main
Office opens it from the Pickups tab, view only). A numbered pin per waiting
Door to Door donation at the landmark the donor picked; tap a pin to see its
landmark and address. Above the map: day buttons (with how many donors are
home that day), landmark chips, and order: Nearest (one way, nearest stop
next, starting at the CSWS office when `DROPOFF_LAT`/`DROPOFF_LNG` are set)
or A to Z. Straight-line distance only, not road routing (Limitation 6).

**3. Disaster Unit asks DRRMO for logistics support for a pickup run**, like
Main Office does for deliveries: a day, the stops in order, trucks /
volunteers / pushcarts. `POST /logistics/pickup-requests`. DRRMO sees it in
the same list. The server checks that every donor is home that day.

**4. Appendix H 7.1 and 7.2.** No driver count any more (a truck comes with
its driver); trucks, volunteers and the new pushcarts can each be None. DRRMO
cards highlight what is needed and when it was requested.

**5. Daniel's QR items.** Donors can save their QR as an image (a small QR
pass with the reference). The Receive scanner can read a QR from a photo.
Scanning still opens the receive pop-up directly. The donor is told in
order, once per donation entry: submitted, received by CSWS, acknowledged by
the CMO.

**6. Oct 11 follow-ups.** Main Office "Pickups" tab is the pickup map
(the Overdue/Today list is gone). Pickups stay inside Cebu province
(`PICKUP_AREA_BBOX`); pickups farther than `PICKUP_MAX_KM` (20) from the
office are red, out of the route, and Main Office can decline them. Donors
can edit or delete a donation while nothing of it was received
(`PUT` / `DELETE /donations/entries/{ref}`, same QR); a declined one can be
fixed (e.g. switched to Drop Off) and is waiting again. No staff
notifications for donor edits/deletes; deleted entries leave every list,
their notifications and any DRRMO pickup run. Tapping a donation
notification opens that donation (and notification taps work again: they
were lost when the list refreshed).

**Schema (1 migration, additive, upgrade/downgrade tested on Postgres):**
`d8f3a1c6b2e4` physical_donations.pickup_days; logistics_requests gets
`request_type` ('Delivery' / 'Pickup'), `pickup_date`, `pickup_batches`, and
`delivery_id` becomes nullable (a check keeps Delivery requests tied to a
delivery).

**Who should check what:**
- **Hoyohoy** (donations): `schemas/physical_donation_schema.py` (pickup
  days rules), `donation_routes.py` (pickup days in every view, Disaster Unit
  may read `/donations/pickups`).
- **Mariquit** (logistics/deliveries): `logistics_router.py`,
  `drrmo_router.request_rows` (pickup runs), `delivery_problems.py` (the
  Disaster Unit cancels only its own pickup runs).
- **Fernandez** (UI): `ui/pickup_days.dart`, `ui/pickup_map.dart`,
  `ui/logistics_cards.dart`, `ui/qr_save.dart`.

**Tests:** `pytest` (new: `test_pickup_days_and_runs.py`,
`test_donation_notice_order.py`), `flutter test test/pickup_days_test.dart`.

---

## Daniel — NEW_CONCERNS (Oct 11), on `copy-develop`

**Status:** Built and tested on `copy-develop`
**Last updated:** Oct 11, 2026

**Mark: one migration to apply on Neon:** `a7c3e5f19b42` (run
`alembic upgrade head` from `backend/app`). Without it, withdrawing a report
fails with `CheckViolation ... chk_disaster_reports_status`: Neon has that
check (it was never in our migrations) and it did not allow "Cancelled".
The migration keeps every status the old check allowed and adds
"Cancelled". It also adds `users.reviewed_at` / `reviewed_by_user_id` for
reviewing individual donor registrations. Upgrade and downgrade tested on
Postgres with the same check as Neon.

**Daniel**
- The Disaster Unit has no pickup map any more. Pickup runs (asking DRRMO
  for trucks/volunteers for a pickup day) now come from the Main Office
  "Pickups" tab, because that is where the map is. `POST
  /logistics/pickup-requests` and `/donations/pickups` are Main Office only.
- The Disaster Unit edits or withdraws its own report while the
  Administrator has not validated it (Reports > Status > "Only my reports").
  `GET /reports/mine`, `PUT /reports/{id}/mine` (a Rejected report goes back
  to Pending and the Administrators are told again), `POST
  /reports/{id}/withdraw` (status "Cancelled": kept for the record, can no
  longer be validated or rejected).

**Jenises**
- Accounts > **Registrations** is the one place where the Administrator
  reviews new registrations, individual donors and organizations alike:
  Not Reviewed / Reviewed / All, Everyone / Individual donors /
  Organizations, search, sort, and Mark Reviewed on each card
  (`PATCH /admin/users/{id}/review` for donors). The separate
  "Organizations" section is gone. The dashboard tile counts both
  ("Registrations to review").
- Tapping a notification moves to the page that already exists (the tab in
  the bottom menu, on the right view) instead of opening a second copy:
  `ui/home_nav.dart`. New report -> Admin Validate (Pending, the report
  outlined first); new organization / donor -> Accounts > Registrations;
  donations -> Receive / Acknowledge / donor Dashboard; deliveries ->
  Deliveries / Incoming aid; logistics -> DRRMO Logistics. Admin and Main
  Office dashboard tiles do the same.

**Ivan** (donor dashboard left to Ivan)
- Fulfillment status chips and sort on every staff report list: Validated
  Reports for CMO, DRRMO and Barangay Rep (no priority chips there), and
  the Administrator's Validate > Validated. No Done sections in staff lists.

**Dave**
- New internal account form uses the app's own cards, fields and buttons.
  The separate "Employee ID" number is gone; the employee ID card stays
  (required on create). A temporary password is still emailed.
- The CMO "Acknowledges" one donation entry (one QR) with one tap, not per
  item: `GET /cmo/entries/pending`, `/cmo/entries/acknowledged`, `POST
  /cmo/entries/{ref}/decide`, `/cmo/entries/{ref}/revert`. The donor's
  status changes to "Acknowledged" by itself (stored as Confirmed, shown as
  "Acknowledged" everywhere). Dave2 items were already done.

**Reminder items (4.4)**
- Barangay Rep has donation records (new "Records" tab): only its own
  barangay's reports, enforced in `GET /donations/records`, without donor
  names or CMO notes.
- Records per report: Records > "Per report" lists each report with its
  status mix; tapping one opens its entries with a status summary on top and
  the same status chips, search, handover filter and sort.

**Tests:** `pytest` 161 passed, including the Postgres models-vs-migrations
check (new: `test_report_edit_withdraw.py`, `test_cmo_entries.py`, barangay
records in `test_donation_records.py`). `flutter test`: fixed the account
form, report filter, accounts, entries and role menu tests. Still failing,
and failing on `copy-develop` without these changes too: 3 in
`donation_info_test`, 1 in `registration_test`, and 2 login tests
(`forgot_password_test`, `widget_test` "Log in on the landing page") since
the username login commits.

---

## Hoyohoy — Auth/Registration (3.3)

**Status:** Done
**Last updated:** Sep 6, 2026

- Donor self-registration, organization self-registration (starts "Pending"
  until an admin approves it), and admin-created internal staff accounts
  (CSWS, CMO, DRRMO, Barangay Rep) — all built on Castillo's
  password-hashing/`require_role()` foundation
- New: `api/v1/auth_router.py` (registration endpoints), `api/v1/admin_router.py`
  (admin-created accounts), `schemas/organization_schema.py`, `schemas/user_schema.py`
- Modified: `models/organization_model.py`, `models/user_rbac_model.py` to
  support the new registration fields
- Removed the old `api/v1/router.py` — routes now split across the new
  router files, so double-check everything is re-wired before merging
- Resolved environment issues (missing `python-jose`, wiped venv, stale DB
  password, missing `SECRET_KEY`) and confirmed registration/RBAC running
  end-to-end (200 OK)

**Note for the team:** touched `models/user_rbac_model.py`, which Ivan's
dashboard/report work also modified — diff this file carefully before merging.

---

---

## Mariquit — Module 2 (3.4, 3.11, 3.12) + Module 4 (3.7) + Module 6 (3.10)

### Done & tested (12/12 pytest passing)

- **3.4 Report Management**: full CRUD on disaster_reports, admin validate/reject
  with audit trail (validated_by, rejection_reason), SMS report ingestion
  (sms_report_metadata). Migrations applied to real Neon DB.
- **3.10 Delivery Tracking & Receipt Confirmation**: deliveries move through
  sequential statuses (Preparing → In Transit → Delivered), barangay confirms
  receipt (receipts table), which auto-recalculates the linked report's
  fulfillment_percentage/verification_status (report_fulfillments).
- Extended validate_report (3.4) to auto-create a report_fulfillments row,
  since 3.10/3.11 both depend on it existing.

- **3.7 Needs Monitoring**: added priority_level filter to GET /reports/,
  plus new GET /reports/monitoring endpoint joining disaster_reports with
  report_fulfillments (joinedload, avoids N+1) — returns fulfillment
  status/percentage/items alongside each report for staff/admin/barangay
  official roles.
- **3.11 AI-Assisted Priority Level Assignment**: rule-based scoring
  (core/priority_engine.py) triggered on report validation — factors in
  affected_families, estimated_quantity, disaster type severity, and
  current fulfillment status. Handles the manuscript's alt flows:
  insufficient data → "Needs Review", missing fulfillment record →
  scored as max unmet need, out-of-range score → "Review Required"
  safety fallback. Scoring weights/thresholds are a team-agreed rule,
  not manuscript-specified (manuscript intentionally leaves the formula
  open — see UC spec p.93-94).
### Still open / needs team input

- DisasterType stub currently only has 1 real row ("Flood") in the actual
  Neon DB — Typhoon/Fire/Earthquake severities in priority_engine.py's
  DISASTER_SEVERITY map are unreachable until whoever owns reference
  tables actually seeds those rows.
- Found a real mismatch: models/report.py's DisasterType stub maps the
  column as `name`, but the actual Postgres column is `type_name` — hasn't
  broken anything yet since nothing reads it, but will the moment code
  (like priority_engine.py) starts using report.disaster_type.name.
  Flagging for whoever owns reference/lookup tables.
  
## Fernandez — Dashboard (3.13)

**Status:** In progress — core endpoints built, pending final verification
**Last updated:** Sep 6, 2026

- Read-only aggregation endpoints added: `/dashboard/summary`, `/reports`,
  `/donations`, `/fulfillment`, `/logistics`
- New minimal models added for tables nobody else had modeled yet:
  physical_donations, donation_confirmations, inventory, deliveries,
  logistics_requests, report_fulfillments (all use `extend_existing=True`
  as a safety net — if Hoyohoy/others build canonical models for these
  tables, swap to their import instead of mine, same way I did for
  DisasterReport)
- Reused real `DisasterReport` model from `models/report.py` — did NOT
  duplicate it
- Protected with `require_role("admin", "csws_staff", "barangay_official")`
  — matches the confirmed role strings used in reports.py
- No writes, no schema changes, no new dependencies

**Blocked on / needs team input:**

- reports.py has an "ASSUMPTION TO VERIFY" comment about role names — if
  that gets corrected, my `DASHBOARD_ROLES` tuple needs the same fix
- CMO and DRRMO role name strings are still unconfirmed (not found
  anywhere in the codebase yet) — dashboard currently doesn't grant them
  access since I don't want to guess wrong; easy one-line fix once
  someone confirms the real values from the `roles` table

**Still to do:**

- Run `uvicorn main:app --reload` and test all 5 endpoints against the
  test admin account
- Confirm empty-table case doesn't error (should return zeros)

---

## Fernandez — UI/UX lead: Sprint 0 design system + app shell, Item 8 landing page

**Status:** Ready for review (branch `feat/0-design-system`)
**Last updated:** Oct 1, 2026

- **Design system** in `mobile/lib/design/`: light and dark themes, Lexend +
  Source Sans 3 type, 8-pt spacing, radius scale, one fixed color per status
  and priority, and components (`AppButton`, `AppTextField` with password eye
  toggle, `AppCard`, `StatCard`, `StatusChip`, `PriorityChip`,
  `FulfillmentBar`, `StatusTimeline`, skeletons, `EmptyView`, `ErrorView`).
  Rules: `docs/design/DESIGN_SYSTEM.md`.
- **Everyone's screens restyled for free:** `ui/widgets.dart` now draws the
  old `Badge2`, `StatTile`, `Progress`, `EmptyState`, `PageHeader` and
  `Loader` with the new components, and re-exports the design system.
  No screen code changed.
- **App shell:** new app bar, bottom bar on phones and side rail on
  tablets/Chrome, Appearance setting (System / Light / Dark) in Profile,
  `_shellActions` slot in `ui/home.dart` for the notification bell.
- **Component gallery:** Profile > Developer tools > Design system gallery,
  with dark-mode and 100/130/200% text switches.
- **Landing page (Item 8)** in `ui/landing/`: shown when signed out. Hero
  with the most urgent report, live stats, how it works, report feed with
  priority filter, Donate as guest / Log in / Create account.
- **Team tooling:** `docs/setup/EMULATOR.md`, `.github/pull_request_template.md`
  (UI review gate checklist).
- Tests: `test/design_system_test.dart`; `test/widget_test.dart` updated for
  the landing page.

**For Mariquit (Item 8 data):** the landing page already calls
`GET /public/reports` and `GET /public/stats` and falls back to
`/lookups` while they return 404. Shapes it expects:
- `/public/reports`: list of validated reports with the same keys as
  `/lookups` `validated_reports` (`id` or `report_id`, `disaster`,
  `barangay`, `sitio`, `priority_level`, `assistance_needed`,
  `affected_families`, `description`, `total_items_needed`,
  `total_items_delivered`, `fulfillment_percentage`). No reporter info.
- `/public/stats`: `{active_reports, families_affected, urgent_reports,
  barangays, donations_received, deliveries_completed}`. Any missing key
  is computed from the reports instead.

**For Mariquit (privacy):** `/lookups` is public and its
`pending_donations` / `received_donations` include QR references. Worth
moving those lists behind auth when you build `/public/*`.

**For everyone:** when you restyle your screens, replace `Brand.ink` /
`Brand.muted` with `colorScheme.onSurface` / `onSurfaceVariant` so they
work in dark mode.

**Next:** Item 10 donor/org dashboards (stat cards, `StatusTimeline` per
donation, supported-report progress, optional self-declared financial log),
then Module 8 delivery screens.

---

## Mariquit — New concerns (Nov 4), on `copy-develop`

**Status:** Built and tested, waiting for team review
**Last updated:** Nov 4, 2026

**Disaster report form**
- Every disaster type fills in its needs by itself, "Other" too
  (`services/need_templates.py`). The "Use suggested" button is gone;
  "Add need" is now below the list.
- "Other" last + "What kind of disaster?": Ivan's PR #102
  (`disaster_reports.disaster_type_other`), merged into `copy-develop`
  together with this work. Ivan's 4 restored types (Flash Flood, Landslide,
  Drought, Disease Outbreak) are kept, since they are already on Neon.
- New item **Municipal Water** (Water, L, 40 L per family in every
  template), with gallon / 200 L drum / 1,000 L tank sizes.

**DRRMO:** the selected dashboard card is only tinted when it has requests,
so "New requests: 0" no longer turns orange.

**Donors**
- The "Hand over by …" line now reads "Bring to the CSWS office by … · N days
  left" and explains that the donation expires if not handed over (this is
  the 14-day Drop Off expiry from Oct 9).
- "Add another item" is at the top; new items appear right under it, so the
  report's needs stay in view. Items are still numbered in the order added.

**Admin / CSWS:** no more "New items to review". An item a donor types under
"Something else" is saved on that donation only (CSWS sees it when the goods
arrive) and never added to anyone's dropdown, so audit finding F-15 stays
fixed. `GET /items/pending`, `/items/{id}/approve` and `/reject` are removed.

**Schema:** migration `e1c7a4b9d352` (additive, after Ivan's
`e2b6d4a8c1f9`, which Neon already has): only the Municipal Water item.
Tested on local Postgres from Neon's state: `alembic upgrade head` runs just
this one step. Re-running `database/seeds/demo_seed.sql` is optional.

---

## Mariquit — UAT post-meeting: multi-barangay events, Kitchen Set, form pop-up (Nov 9)

**Status:** On `copy-develop` (Nov 10). Needs `alembic upgrade head` on the database (migration `e4f1a9c3b7d2`) and cross-module review
**Last updated:** Nov 10, 2026

1. **NF-003 multi-barangay events** (UAT concern 1): one form, one report
   per barangay, grouped as one event; donors get one card and pick the
   barangay. Details: `docs/architecture/multi-barangay-events.md`.
   Migration `e4f1a9c3b7d2`.
2. **Kitchen Set** (concern 5): new item (Kitchen, sets) in the migration and
   `demo_seed.sql`; the Fire preset suggests 1 per family (team assumption).
3. **"Please complete the form" pop-up** (concern 6): submitting a report
   with something missing lists what, e.g. "Enter a quantity for Rice".
4. **Preset amounts** (concern 6): typing the affected families fills every
   preset item that still has no amount, also after the reporter changed
   the list. Typed amounts are never overwritten.
5. Report cards show "Part of <event>" for a report of a multi-barangay
   event (staff lists and the guest landing page); `GET /public/reports`
   sends `event_id` / `event_name` so guests get the "Donating to" selector.

Cross-module review: M3 `need_templates.py` (Castillo), M4 donate form and
donor feed (Hoyohoy), M9 dashboard cards (Fernandez).

---

## Module 10 — Beneficiary Distribution (defense revision, Dec 2026), on `copy-develop`

**Status:** Built and tested in 5 phases, each reviewed before the next. Needs `alembic upgrade head` on Neon (3 migrations) and cross-module review
**Last updated:** Dec 3, 2026

The panel's "defended with major revisions": the system stopped at the
barangay. It now follows the goods down to the families who receive them.
Families have **no account and no login role**: a reference number
(`BEN-2026-000231`) plus their phone number, or a 6-digit PIN for a walk-in
without a phone, identifies them (like guest donors).

**1. Registration (landing page).** "Register your family" next to Donate
as guest. One family per disaster report: names, barangay, sitio, an open
validated report of that barangay, phone, household size, valid ID photo,
optional other members who may claim, and the Data Privacy (RA 10173)
consent. Same phone in the same report is refused; same head name +
barangay + sitio is saved but flagged "possible duplicate". The answer
never says anything about another family (the taken-phone message is the
same whether that record is Pending, Verified or Rejected). At most
`BENEFICIARY_MAX_PER_IP_HOUR` (20) public registrations per connection an
hour; a hidden bot field. The rep(s) of that barangay get one grouped notice
per report ("3 new families registered for ..."), no names.

**2. Verification (Barangay Receiving Representative, own barangay only).**
Beneficiaries list with filters (report, sitio, status, possible
duplicates, search) and paging; Verify, Reject (reason), Reopen (duplicate
checks run again), Merge duplicate, Not a duplicate, Add phone. CSWS Main
Office, the Administrator and the CSWS Disaster Unit read only. ID photos:
only the rep of that barangay and CSWS Main Office (not the Administrator,
not the Disaster Unit). CSWS Main Office closes / reopens a report's
beneficiary list (stops registrations; starts / stops the ID-photo clock).

**3–4. Distribution and release.** One distribution per Confirmed delivery;
stock = what the barangay counted on the receipt. The rep sets a family pack
(with "enough for about N families"), then gives goods one family at a time:
find (QR scan, BEN- number, or name) → checks (Pending can be verified on
the spot; Rejected and possible duplicates are blocked) → receiver (head,
allowed claimant, or another person + relationship) → items (never above
what is left) → signature (+ optional photo) → `RL-2026-000512`. One release
per family per delivery: a second one needs an override reason (a partial
unique index backs this up). Walk-ins: same duplicate checks, verified at
once, never rate-limited; no phone → a PIN shown once (only a keyed hash is
stored). Void: same Philippine day, reason required, quantities come back,
rows are never deleted.

**HARD RULE (stock):** released per item never goes above received. Every
release and void locks the distribution row first (as m5 F-06), then adds up;
proven with two Postgres sessions racing for the last sacks.

**5. Distribution report.** Worked out from the records: families served vs
affected vs registered / verified, per item received / given / returned /
left, walk-ins, proxies, overrides (with reasons), voids, verified families
not served. The rep adds remarks, a proof photo and the leftover choice and
submits; CSWS Main Office accepts or asks (Needs clarification needs a note;
then only remarks, leftover and photo change). **Held for next round**:
after Accepted the rep can Resume. **Return to CSWS**: a pending return
("Return pending" everywhere) that CSWS Main Office confirms after accepting
the report, with what it counted (reason if different); only then do the
goods go back into that report's inventory (m5 `add_to_stock`), never twice.

**6. Status and complaints (public).** "Check my relief status": reference +
phone (or PIN) → status (rejection reason; a merged duplicate never shows
the other record's reference), the family QR with "Save as image", every
release (date, items, receiver, recorded by), and its complaints. "Report a
problem" goes to CSWS Main Office only, never the barangay; at most
`BENEFICIARY_MAX_OPEN_COMPLAINTS` (3) open per family. 5 wrong tries per
reference in 15 minutes → 429 (shared by lookup and complaints).

**7. Transparency figures (counts only, never names).** Families served =
distinct households with a release that is not voided. Barangay dashboard,
CSWS Main Office dashboard (per barangay and per disaster event, plus reports
to review, returns pending, open complaints), CSWS Disaster Unit dashboard
section (`GET /dashboard/beneficiaries`), public report and stats, and donor
My giving: "A delivery carrying your donation reached N families in <barangay>."

**8. Privacy.** ID photos are deleted `BENEFICIARY_ID_RETENTION_DAYS` (30)
days after a list is closed: upload row, stored copy and file; releases and
signatures stay. It runs without a scheduler on the existing clean-up paths
(uploads made without logging in, the lazy donation expiry check that lists
and dashboards run on load) and whenever `GET /beneficiaries` loads, so it
never depends on public traffic. No names, phone numbers or PINs in log lines
or audit rows (ids and statuses only).

**Optional daily cron (recommended for the RA 10173 promise):** the same job
as the donation expiry, which now also reports `purged_id_photos`:
`POST /donations/expiry/run` with header `X-Cron-Token: <DONATION_CRON_TOKEN>`.

**Endpoints (backend `core/m10_beneficiary_distribution/`):**
- Public: `POST /public/beneficiaries`, `GET /public/beneficiaries/reports`,
  `POST /public/beneficiaries/status`, `POST /public/beneficiaries/complaints`
- Households: `GET /beneficiaries`, `/counts`, `/{id}`, `/{id}/id-photo`;
  `POST /beneficiaries/{id}/verify|reject|reopen|merge|not-duplicate`;
  `PATCH /beneficiaries/{id}/phone`; `POST /beneficiaries/reports/{rid}/close|reopen`
- Distribution: `POST|GET /distributions`, `GET /distributions/{id}`,
  `PUT /{id}/pack`, `GET /{id}/find`, `POST /{id}/walk-in`,
  `POST|GET /{id}/releases`, `GET /{id}/report`, `POST /{id}/submit|review|resume`,
  `GET /{id}/proof-photo`, `POST /releases/{id}/void`,
  `GET /releases/{id}/signature|photo`
- CSWS: `GET /distribution-returns`, `POST /distribution-returns/{id}/confirm`,
  `GET /beneficiary-complaints`, `POST /beneficiary-complaints/{id}/resolve`
- Dashboards: `beneficiaries` block in `/dashboard/barangay` and
  `/dashboard/csws-main`; `GET /dashboard/beneficiaries`; `families_served`
  in `/public/reports` and `/public/stats`; `families_reached` in `/donations/mine`

**Schema (3 migrations, additive only, upgrade/downgrade tested on Postgres):**
- `a1b3c5d7e9f2` beneficiary_households, beneficiary_claimants,
  beneficiary_report_closures
- `b2c4d6e8f0a3` distributions, distribution_pack_items, beneficiary_releases
  (partial unique index `uq_beneficiary_releases_once`),
  beneficiary_release_items
- `c3d5e7f9a1b4` report columns on distributions, distribution_returns
  (+items), beneficiary_complaints, households.registered_distribution_id
- Upload purposes: `beneficiary_id` (public), `release_signature`,
  `release_photo`, `distribution_proof` (reps); the last three are kept like
  receipts. `.env` (optional): `BENEFICIARY_MAX_PER_IP_HOUR=20`,
  `BENEFICIARY_MAX_OPEN_COMPLAINTS=3`, `BENEFICIARY_ID_RETENTION_DAYS=30`.

**Mobile (`mobile/lib/core/m10_beneficiary_distribution/`):** landing entries
and public screens; the rep's new **Families** tab (Beneficiaries /
Distribute, release flow, walk-in, report); CSWS Main Office Families section
on its dashboard (reviews, returns, complaints); Disaster Unit counts section;
barangay dashboard figure; My giving line. **Family QR scanning works like
CSWS Receive:** "Scan family QR" on top of the Families tab and as the main
button of a distribution (shared camera `ScannerPage`, "Scan from a photo"
too); the family opens at once (Check step when a distribution is Ongoing,
otherwise its record); donation QRs and other codes are refused with a clear
message; "Scan next family" after each release. Screenshots of every new screen:
`docs/screenshots/m10/` (regenerate with
`flutter test test/m10_beneficiary_distribution/screenshots_test.dart --dart-define=SCREENSHOTS=true`).

**Who should check what:**
- **Castillo (m5 inventory):** two changes in `core/m5_inventory/inventory.py`
  `expected_stock()`, which `scripts/rebuild_inventory.py` uses:
  (1) **fix, separate commit `b952167`**: items of **cancelled** deliveries are
  no longer subtracted (cancelling already puts them back in stock, so a
  rebuild used to lower those reports' stock); (2) confirmed leftover returns
  from barangays are added, so a rebuild keeps them. Run
  `test_inventory_paths.py`.
- **Mariquit (m8 deliveries):** distributions read `receipt_items`
  (received_quantity, the sent quantity for old receipts) and only start on
  Confirmed deliveries. Nothing in m8 changed. `ScannerPage` takes an optional
  title/prompt (defaults unchanged).
- **Hoyohoy (m4 donations):** `/donations/mine` adds `families_reached`;
  `donation_expiry.expire_overdue()` also runs registered retention jobs
  (`purged_id_photos`). The QR pass (`qr_save.dart`) takes optional words;
  the donation QR is unchanged.
- **Fernandez (m9 / UI):** new blocks on the barangay and CSWS dashboards,
  the Disaster Unit section, landing entries, `families_served` in the public
  endpoints. Separate commit `8bc3783` fixes **only the test**
  `test_csws_dashboard::test_overview_four_cards_inventory_and_activity`
  (it failed after 23:00 Manila; dashboard code unchanged).
- **Castillo (shared uploads):** `core/shared/uploads.py` gains the purposes
  above, a retention-job hook (`register_retention_job`), and keeps claimed
  `beneficiary_id` photos out of the unclaimed purge and the 200 MB cap.
- **Mark (Neon):** `alembic upgrade head` from `backend/app` (3 migrations).
  Optionally schedule the daily cron above.

**Tests:** backend `pytest` 751 passed (Postgres tests included with
`TEST_POSTGRES_URL`); new: `tests/m10_beneficiary_distribution/` (stock
limit, once per delivery + override, barangay scoping on every endpoint, void
restoring the balance, duplicate detection, public endpoints exposing no other
family's data, retention, the two-session race). Flutter (3.47.6):
`flutter analyze --no-fatal-infos` clean, `flutter test` 364 passed (24 new),
`flutter build apk --debug` and `flutter build web` built. Note:
`test_pickup_plan::test_not_home_moves_the_stop_and_tells_the_donor` failed
earlier during this work and passed in the last run (it seems to depend on
the time of day); left untouched.

**Limitations:**
- **No offline release recording yet.** The rep needs internet at the
  distribution; the stock lock and once-per-delivery check run on the server.
- **No SMS confirmation to families.** They check their status on the home
  page (reference + phone or PIN). SMS is future work.
- The family screens open from the landing page but have no web address of
  their own yet (`/families/...`); a browser refresh returns to the home page.
- The ID photo is kept until 30 days after CSWS closes the list; if a list
  is never closed, the photos stay (close each list after the last round).
- "Reached N families" counts the families of every delivery that carried
  the donor's goods, not only the families who got that donor's own items
  (deliveries pool goods), hence the wording "A delivery carrying your donation".
