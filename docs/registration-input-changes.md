# Registration Input Changes

## Email addresses

Donor and organization registration now restrict the part of an email address
before `@` to ASCII letters, numbers, and underscores. The mobile form filters
other characters as the user types or pastes. The part after `@` can still
contain the characters needed for a normal email domain, including dots and
hyphens.

The backend applies the same rule to both self-registration endpoints, so
requests that bypass the mobile form are also checked. Email addresses are
still normalized to lowercase when saved.

Relevant files: 

- `mobile/lib/core/shared/input_formatters.dart`
- `mobile/lib/core/shared/validators.dart`
- `mobile/lib/core/m1_user_management/register_screen.dart`
- `backend/app/core/shared/validators.py`
- `backend/app/core/m1_user_management/user_schema.py`
- `backend/app/core/m1_user_management/organization_schema.py`

## First and last names

On the mobile donor and organization registration forms, first and last names
are converted to uppercase as the user types. Lowercase input is accepted and
immediately displayed in uppercase; standard name separators (spaces, hyphens,
apostrophes, and periods) are preserved. This is a form input behavior; the
backend's existing name normalization has not been changed.

Relevant files:

- `mobile/lib/core/shared/input_formatters.dart`
- `mobile/lib/core/m1_user_management/register_screen.dart`

## Validation

- `flutter test test\m1_user_management\registration_test.dart` (run from
  `mobile`) — passed, 10 tests.
- Dart formatter check for the changed mobile files — passed.
- Backend Python syntax and registration-email helper checks — passed.
- The backend pytest suite was not run because `pytest` is not installed in
  this environment.

Focused mobile registration tests are in
`mobile/test/m1_user_management/registration_test.dart`; backend registration
coverage is in `backend/app/tests/m1_user_management/test_registration_uploads.py`.
The mobile tests verify that lowercase first- and last-name input is displayed
in uppercase.
