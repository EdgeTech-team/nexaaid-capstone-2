// Module 10: the public family screens (no account).
//  - Check my relief status: reference + phone (or PIN); the QR with "Save as
//    image"; the goods received; the PIN reminder only after a PIN lookup
//  - Report a problem: sent with the same proof, to CSWS only
//  - Register your family: nothing is sent until the form is complete; the
//    disasters are loaded for the chosen barangay; the result shows the
//    reference number and QR
//  - Landing page: Register your family / Check my relief status
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/core/m10_beneficiary_distribution/family_common.dart';
import 'package:mobile/core/m10_beneficiary_distribution/family_public_screens.dart';
import 'package:mobile/core/m9_dashboards/landing/landing_v2.dart';
import 'package:mobile/core/shared/api.dart';
import 'package:mobile/core/shared/design/design.dart';

import 'fake_family_server.dart';

void main() {
  setUpAll(() => AppTheme.useGoogleFonts = false);
  tearDown(() => Api.instance.token = null);

  Future<void> pump(WidgetTester tester, Widget home) async {
    tester.view.physicalSize = const Size(800, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(theme: AppTheme.light(), home: home));
    await tester.pumpAndSettle();
  }

  testWidgets('status by reference and phone shows the QR, goods and no PIN note', (tester) async {
    final server = FakeFamilyServer((req) {
      if (req.url.path == '/public/beneficiaries/status') return json(statusOut());
      return null;
    });
    await http.runWithClient(() async {
      await pump(tester, const CheckStatusScreen(reference: 'BEN-2026-000007'));
      await tester.enterText(find.widgetWithText(TextFormField, 'Phone number'), '0917 123 4567');
      await tester.tap(find.text('Check'));
      await tester.pumpAndSettle();

      // The field keeps digits only (spaces are dropped as they are typed).
      expect(server.body('/public/beneficiaries/status'),
          {'reference_no': 'BEN-2026-000007', 'phone': '09171234567'});
      expect(find.text('Checked by your barangay'), findsOneWidget);
      expect(find.text('BEN-2026-000007'), findsWidgets);
      expect(find.text('Save as image'), findsOneWidget);
      expect(find.text('• 5 kg Rice'), findsOneWidget);
      expect(find.text('Received by Lorna Tan'), findsOneWidget);
      expect(find.textContaining('Keep your PIN safe'), findsNothing);
    }, () => server.client);
  });

  testWidgets('scanning the family QR fills the reference; the phone is still asked', (tester) async {
    addTearDown(resetMyFamilyScanner);
    scanMyFamilyQr = (_) async => ' ben-2026-000042\n';
    final server = FakeFamilyServer((req) =>
        req.url.path == '/public/beneficiaries/status' ? json(statusOut()) : null);
    await http.runWithClient(() async {
      await pump(tester, const CheckStatusScreen());
      await tester.tap(find.byKey(const Key('status-scan-qr')));
      await tester.pumpAndSettle();
      expect(find.widgetWithText(TextFormField, 'BEN-2026-000042'), findsOneWidget);
      // Nothing is sent on the scan alone: the QR is not proof by itself.
      expect(server.to('/public/beneficiaries/status'), isEmpty);

      await tester.enterText(find.widgetWithText(TextFormField, 'Phone number'), '09171234567');
      await tester.tap(find.text('Check'));
      await tester.pumpAndSettle();
      expect(server.body('/public/beneficiaries/status'),
          {'reference_no': 'BEN-2026-000042', 'phone': '09171234567'});
    }, () => server.client);
  });

  testWidgets('a donation QR or another code is refused and the box is left alone', (tester) async {
    addTearDown(resetMyFamilyScanner);
    final codes = ['DON-1A2B3C4D', 'https://example.com', null];
    scanMyFamilyQr = (_) async => codes.removeAt(0);
    await pump(tester, const CheckStatusScreen(reference: 'BEN-2026-000007'));
    await tester.tap(find.byKey(const Key('status-scan-qr')));
    await tester.pumpAndSettle();
    expect(find.textContaining('That is a donation QR'), findsOneWidget);
    await tester.tap(find.byKey(const Key('status-scan-qr')));
    await tester.pumpAndSettle();
    expect(find.textContaining('not a family relief QR'), findsOneWidget);
    // Closing the camera changes nothing.
    await tester.tap(find.byKey(const Key('status-scan-qr')));
    await tester.pumpAndSettle();
    expect(find.widgetWithText(TextFormField, 'BEN-2026-000007'), findsOneWidget);
  });

  test('family size: 1 to 50', () {
    expect(familySizeRule('0'), isNotNull);
    expect(familySizeRule('51'), isNotNull);
    expect(familySizeRule(''), isNotNull);
    expect(familySizeRule('1'), isNull);
    expect(familySizeRule('50'), isNull);
  });

  testWidgets('register: family size takes 2 digits; relationship is picked from a list', (tester) async {
    final server = FakeFamilyServer((req) => req.url.path == '/lookups'
        ? json({'barangays': [], 'sitios': []})
        : null);
    await http.runWithClient(() async {
      await pump(tester, const RegisterFamilyScreen());
      await tester.enterText(find.byKey(const Key('family-members')), '123');
      await tester.pump();
      expect(find.widgetWithText(TextFormField, '12'), findsOneWidget);

      await tester.ensureVisible(find.text('Add a person'));
      await tester.tap(find.text('Add a person'));
      await tester.pumpAndSettle();
      await tester.tap(find.byType(DropdownButtonFormField<String>));
      await tester.pumpAndSettle();
      for (final r in ['Wife', 'Husband', 'Grandmother', 'Other relative']) {
        expect(find.text(r), findsWidgets);
      }
      await tester.tap(find.text('Wife').last);
      await tester.pumpAndSettle();
      // A relationship with no name is caught before anything is sent.
      await tester.ensureVisible(find.text('Register my family'));
      await tester.tap(find.text('Register my family'));
      await tester.pumpAndSettle();
      expect(server.to('/public/beneficiaries'), isEmpty);
      expect(find.text('Required'), findsWidgets);
      expect(familyRelationships, contains('Wife'));
    }, () => server.client);
  });

  testWidgets('a PIN lookup reminds the family to keep the PIN, never shows it', (tester) async {
    final server = FakeFamilyServer((req) =>
        req.url.path == '/public/beneficiaries/status' ? json(statusOut(withRelease: false)) : null);
    await http.runWithClient(() async {
      await pump(tester, const CheckStatusScreen(reference: 'BEN-2026-000007'));
      await tester.tap(find.text('No phone? Use the PIN from your barangay'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextFormField, '6-digit PIN'), '048213');
      await tester.tap(find.text('Check'));
      await tester.pumpAndSettle();
      expect(server.body('/public/beneficiaries/status'),
          {'reference_no': 'BEN-2026-000007', 'pin': '048213'});
      expect(find.textContaining('Keep your PIN safe'), findsOneWidget);
      expect(find.text('048213'), findsNothing);
      expect(find.text('Nothing yet.'), findsOneWidget);
    }, () => server.client);
  });

  testWidgets('a wrong number shows the server answer', (tester) async {
    final server = FakeFamilyServer((req) => json({
          'detail': 'We could not find a registration with that reference number and phone number or PIN.'
        }, 404));
    await http.runWithClient(() async {
      await pump(tester, const CheckStatusScreen(reference: 'BEN-2026-000007'));
      await tester.enterText(find.widgetWithText(TextFormField, 'Phone number'), '09179999999');
      await tester.tap(find.text('Check'));
      await tester.pumpAndSettle();
      expect(find.textContaining('We could not find a registration'), findsOneWidget);
    }, () => server.client);
  });

  testWidgets('Report a problem goes out with the same proof', (tester) async {
    final server = FakeFamilyServer((req) => switch (req.url.path) {
          '/public/beneficiaries/status' => json(statusOut()),
          '/public/beneficiaries/complaints' => json({'reference_no': 'CP-2026-000001', 'status': 'Open'}, 201),
          _ => null,
        });
    await http.runWithClient(() async {
      await pump(tester, const CheckStatusScreen(reference: 'BEN-2026-000007'));
      await tester.enterText(find.widgetWithText(TextFormField, 'Phone number'), '09171234567');
      await tester.tap(find.text('Check'));
      await tester.pumpAndSettle();
      expect(find.text('Problems go to the CSWS office only, not to the barangay.'), findsOneWidget);
      await tester.ensureVisible(find.text('Report a problem'));
      await tester.tap(find.text('Report a problem'));
      await tester.pumpAndSettle();
      await tester.tap(find.byType(DropdownButtonFormField<String>).first);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Wrong quantity').last);
      await tester.pumpAndSettle();
      // Which release: the family's own releases, or none.
      expect(find.text(notAboutARelease), findsOneWidget);
      await tester.tap(find.byType(DropdownButtonFormField<String>).last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('RL-2026-000022').last);
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextFormField).last, 'We got 2 kg only');
      await tester.tap(find.text('Send'));
      await tester.pumpAndSettle();
      expect(server.body('/public/beneficiaries/complaints'), {
        'reference_no': 'BEN-2026-000007',
        'phone': '09171234567',
        'complaint_type': 'Wrong quantity',
        'release_no': 'RL-2026-000022',
        'note': 'We got 2 kg only',
      });
      await tester.pump(const Duration(seconds: 6));
      await tester.pumpAndSettle();
    }, () => server.client);
  });

  testWidgets('registration sends nothing until complete and loads the barangay disasters', (tester) async {
    final server = FakeFamilyServer((req) => switch (req.url.path) {
          '/lookups' => json({
              'barangays': [
                {'id': 1, 'name': 'Barangay Test'},
              ],
              'sitios': [
                {'id': 1, 'name': 'Sitio Test', 'barangay_id': 1},
              ],
            }),
          '/public/beneficiaries/reports' => json([
              {'report_id': 3, 'label': '#3 Flood - Barangay Test', 'created_at': '2026-12-01T00:00:00Z'},
            ]),
          _ => null,
        });
    await http.runWithClient(() async {
      await pump(tester, const RegisterFamilyScreen());
      await tester.tap(find.byKey(const Key('family-barangay')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Barangay Test').last);
      await tester.pumpAndSettle();
      expect(server.to('/public/beneficiaries/reports', 'GET').single.url.queryParameters,
          {'barangay_id': '1'});
      // The only open disaster is chosen for them.
      expect(find.text('#3 Flood - Barangay Test'), findsOneWidget);
      expect(find.text('Sitio'), findsOneWidget);

      await tester.ensureVisible(find.text('Register my family'));
      await tester.tap(find.text('Register my family'));
      await tester.pumpAndSettle();
      expect(server.to('/public/beneficiaries'), isEmpty);
      expect(find.text('Please fill in the parts marked in red.'), findsOneWidget);
      expect(find.text('Required'), findsWidgets);
    }, () => server.client);
  });

  testWidgets('after registering: reference number, QR and the next step', (tester) async {
    await pump(
      tester,
      const FamilyRegisteredScreen(result: {
        'reference_no': 'BEN-2026-000231',
        'status': 'Pending',
        'qr_image_base64': tinyPng,
      }),
    );
    expect(find.text('Your family is registered.'), findsOneWidget);
    expect(find.text('BEN-2026-000231'), findsOneWidget);
    expect(find.text('Save as image'), findsOneWidget);
    expect(find.text('Check my relief status'), findsOneWidget);
    expect(base64Decode(tinyPng), isNotEmpty);
  });

  testWidgets('the landing hero has the family entries next to Donate as guest', (tester) async {
    var registered = 0, checked = 0;
    await pump(
      tester,
      Scaffold(
        body: SingleChildScrollView(
          child: LandingHeroBanner(
            reports: const [],
            loading: false,
            onLogIn: () {},
            onCreateAccount: () {},
            onDonateAsGuest: () {},
            onDonate: (_) {},
            onOpen: (_) {},
            onRegisterFamily: () => registered++,
            onCheckFamilyStatus: () => checked++,
          ),
        ),
      ),
    );
    expect(find.text('Donate as guest'), findsOneWidget);
    expect(find.text('Affected by the disaster?'), findsOneWidget);
    await tester.tap(find.text('Register your family'));
    await tester.tap(find.text('Check my relief status'));
    expect((registered, checked), (1, 1));
  });
}
