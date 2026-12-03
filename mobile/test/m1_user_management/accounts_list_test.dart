// UC-A1: Accounts > Accounts list. Each row opens the account detail
// screen (Edit details, Deactivate). The old ⋮ menu with its limited
// "Edit" dialog (contact number and barangay only) is gone.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/core/shared/design/design.dart';
import 'package:mobile/core/m1_user_management/account_detail_screen.dart';
import 'package:mobile/core/m1_user_management/admin_screens.dart';
import 'package:mobile/core/m4_donation_management/donation_info.dart'
    show BarangayDonationInfoScreen;
import 'package:mobile/core/shared/api.dart';

/// Answers the few API calls these screens make, without a server.
final _accountRequestLimits = <String>[];

final _server = MockClient((req) async {
  if (req.url.path == '/admin/users') {
    _accountRequestLimits.add(req.url.queryParameters['limit'] ?? '');
  }
  final body = switch (req.url.path) {
    '/admin/users' => [
      {
        'user_id': 7,
        'name': 'Maria Santos',
        'email': 'maria@example.com',
        'role': 'Individual Donor',
        'is_active': true,
        'assigned_barangay': null,
        'organization': null,
      },
    ],
    '/admin/users/7' => {
      'user_id': 7,
      'first_name': 'Maria Santos',
      'last_name': '',
      'email': 'maria@example.com',
      'contact_number': '09170000010',
      'role': 'Individual Donor',
      'is_active': true,
      'id_type': null,
      'created_at': '2026-09-01T08:00:00',
    },
    '/admin/users/7/documents' => <Object>[],
    '/lookups' => {
      'barangays': [
        {'id': 1, 'name': 'Tipolo'},
      ],
    },
    _ => {'detail': 'not mocked: ${req.url.path}'},
  };
  return http.Response(jsonEncode(body), 200);
});

void main() {
  setUpAll(() => AppTheme.useGoogleFonts = false);

  testWidgets('Account rows have no ⋮ menu; tapping opens the detail screen', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(800, 2000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await http.runWithClient(() async {
      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(),
          home: const Scaffold(body: UsersScreen()),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Maria Santos'), findsOneWidget);
      // problema_napud 1.2: one section, the status is a filter beside
      // the role.
      expect(find.text('All accounts'), findsOneWidget);
      expect(find.text('All roles'), findsOneWidget);
      expect(find.byKey(const ValueKey('accounts-status')), findsOneWidget);
      expect(
        tester.getCenter(find.text('All roles')).dy,
        closeTo(
          tester.getCenter(find.byKey(const ValueKey('accounts-status'))).dy,
          8,
        ),
      );
      expect(find.byType(PopupMenuButton<String>), findsNothing);
      expect(find.byTooltip('Actions'), findsNothing);
      expect(find.text('Edit'), findsNothing);
      expect(find.text('Deactivate'), findsNothing);

      await tester.tap(find.text('Maria Santos'));
      await tester.pumpAndSettle();
      expect(find.byType(AccountDetailScreen), findsOneWidget);
      expect(find.text('Edit details'), findsOneWidget);
      expect(find.text('Deactivate account'), findsOneWidget);
    }, () => _server);
  });

  testWidgets('Admin accounts page size is custom and bounded by API limit', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(800, 2000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    _accountRequestLimits.clear();

    await http.runWithClient(() async {
      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(),
          home: const Scaffold(body: UsersScreen()),
        ),
      );
      await tester.pumpAndSettle();
      expect(_accountRequestLimits.last, '10');

      final pageSizeField = find.byKey(const ValueKey('accounts-page-size'));
      await tester.enterText(pageSizeField, '25');
      await tester.tap(find.byKey(const ValueKey('accounts-page-size-apply')));
      await tester.pumpAndSettle();
      expect(_accountRequestLimits.last, '25');

      await tester.enterText(pageSizeField, '101');
      await tester.tap(find.byKey(const ValueKey('accounts-page-size-apply')));
      await tester.pumpAndSettle();
      expect(find.text('Enter a number from 1 to 100'), findsOneWidget);
      expect(_accountRequestLimits.last, '25');
    }, () => _server);
  });

  testWidgets('Accounts has a Donation info section (adviser item 7)', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(800, 2000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    Api.instance.role = Roles.admin;
    addTearDown(() => Api.instance.role = null);

    await http.runWithClient(() async {
      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(),
          home: const Scaffold(body: AccountsHub()),
        ),
      );
      await tester.pumpAndSettle();
      // The section buttons scroll sideways on narrow screens.
      await tester.ensureVisible(find.text('Donation info'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Donation info'));
      await tester.pumpAndSettle();
      expect(find.byType(BarangayDonationInfoScreen), findsOneWidget);
      expect(find.text('Choose a barangay'), findsOneWidget);
    }, () => _server);
  });
}
