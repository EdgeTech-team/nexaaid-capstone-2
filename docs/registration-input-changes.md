# Registration Input Changes

Commit `be577ca` ("M1: stricter registration inputs and adjustable rows per
page") added two registration input rules and an adjustable page size. The two
input rules were removed again in a follow-up commit ("M1: remove email-name
restriction and name uppercasing; keep rows per page"); the page size stays.

## Email addresses (rule removed)

`be577ca` limited the part of a registration email before `@` to letters,
numbers and underscores, on the mobile form (characters filtered while typing)
and in the backend (`clean_registration_email`). That rule is gone. Email
validation is back to exactly what it was before `be577ca`:

- Backend: donor and organization registration use `clean_email` again
  (trimmed, lowercased, at most 150 characters) on top of Pydantic's
  `EmailStr`. `clean_registration_email` no longer exists.
- App: `Validators.email` checks the usual `name@domain.tld` shape only; the
  email field no longer filters characters. Dots, hyphens and plus signs before
  `@` (e.g. `maria.cruz@example.com`) are accepted again.

## First and last names (rule removed)

`be577ca` turned first and last names into UPPERCASE while typing. That is
gone: the registration form capitalizes the first letter of each word again
(`nameFormatters`, `TextCapitalization.words`), exactly as before, and the
backend keeps its existing name cleaning (it was never changed).

## Rows per page (kept)

The Administrator's accounts list keeps the adjustable "Rows per page"
(`admin_screens.dart`, `PagedController.setPageSize` in `paginated_list.dart`,
covered by `test/m1_user_management/accounts_list_test.dart`).

## Validation

- `pytest tests/cross_module tests/m1_user_management` (from `backend/app`)
- `flutter analyze --no-fatal-infos` and `flutter test test/m1_user_management`
  (from `mobile`)

`backend/app/tests/m1_user_management/test_registration_uploads.py` checks that
registration accepts dots, hyphens and plus signs before `@` again;
`mobile/test/m1_user_management/registration_test.dart` checks the same in the
app and that names are capitalized per word, not uppercased.
