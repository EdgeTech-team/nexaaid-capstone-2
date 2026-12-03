// Module 10 input rules.
//  - Every phone field (public registration, walk-in, "add phone later",
//    "Check my relief status"): digits only, 11 at most, 09XXXXXXXXX. A 12th
//    digit or a letter cannot be typed. The PIN field stays 6 digits.
//  - Barangay and sitio are dropdowns (from /lookups); the sitio list follows
//    the chosen barangay and is cleared when the barangay changes. Walk-ins:
//    the distribution's barangay only, its sitios only.
//  - The rep's Beneficiaries list filters by the same sitio dropdown.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/core/m10_beneficiary_distribution/beneficiaries_view.dart';
import 'package:mobile/core/m10_beneficiary_distribution/family_common.dart';
import 'package:mobile/core/m10_beneficiary_distribution/family_public_screens.dart';
import 'package:mobile/core/m10_beneficiary_distribution/release_flow.dart';
import 'package:mobile/core/shared/api.dart';
import 'package:mobile/core/shared/design/design.dart';

import 'fake_family_server.dart';

/// Two barangays, Sitio 1 to Sitio 10 each (like the demo seed).
final _lookups = {
  'barangays': [
    {'id': 1, 'name': 'Banilad'},
    {'id': 2, 'name': 'Looc'},
  ],
  'sitios': [
    for (final b in [1, 2])
      for (var n = 1; n <= 10; n++)
        {'id': b * 100 + n, 'name': '${b == 1 ? 'Banilad' : 'Looc'} Sitio $n', 'barangay_id': b},
  ],
};

http.Response? _routes(http.Request req) => switch (req.url.path) {
  '/lookups' => json(_lookups),
  '/auth/me' => json({'assigned_barangay_id': 1}),
  '/public/beneficiaries/reports' => json([
      {'report_id': 3, 'label': '#3 Flood', 'created_at': '2026-12-01T00:00:00Z'},
    ]),
  '/beneficiaries' => json([household], 200, {'x-total-count': '1'}),
  '/beneficiaries/counts' => json({'registered': 1, 'verified': 1}),
  _ => null,
};

void main() {
  setUpAll(() => AppTheme.useGoogleFonts = false);
  setUp(() => Api.instance.token = 'test-token');
  tearDown(() {
    Api.instance.token = null;
    Api.instance.role = null;
  });

  Future<void> pump(WidgetTester tester, Widget home) async {
    tester.view.physicalSize = const Size(800, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(theme: AppTheme.light(), home: home));
    await tester.pumpAndSettle();
  }

  String textOf(WidgetTester tester, Finder field) =>
      tester.widget<EditableText>(find.descendant(of: field, matching: find.byType(EditableText))).controller.text;

  /// Types into [field] and returns what the field kept.
  Future<String> type(WidgetTester tester, Finder field, String text) async {
    await tester.enterText(field, text);
    await tester.pump();
    return textOf(tester, field);
  }

  Future<void> expectPhoneRules(WidgetTester tester, Finder field) async {
    expect(await type(tester, field, '091712345678'), '09171234567', reason: '12th digit');
    expect(await type(tester, field, '09a17b123c4567'), '09171234567', reason: 'letters dropped');
    expect(await type(tester, field, 'abcdefg'), '', reason: 'letters only');
    expect(await type(tester, field, '+63 917-123'), '63917123', reason: 'symbols dropped');
  }

  testWidgets('public registration phone: 11 digits, digits only, must start 09', (tester) async {
    await http.runWithClient(() async {
      await pump(tester, const RegisterFamilyScreen());
      final phone = find.byKey(const Key('family-phone'));
      await expectPhoneRules(tester, phone);
      // A wrong start is refused when sending.
      await type(tester, phone, '08171234567');
      await tester.ensureVisible(find.text('Register my family'));
      await tester.tap(find.text('Register my family'));
      await tester.pumpAndSettle();
      expect(find.text('Must be 11 digits, e.g. 09171234567'), findsOneWidget);
    }, () => FakeFamilyServer(_routes).client);
  });

  testWidgets('status lookup: phone 11 digits; PIN 6 digits', (tester) async {
    await pump(tester, const CheckStatusScreen(reference: 'BEN-2026-000007'));
    await expectPhoneRules(tester, find.byKey(const ValueKey('status-phone')));
    await tester.tap(find.text('No phone? Use the PIN from your barangay'));
    await tester.pumpAndSettle();
    final pin = find.byKey(const ValueKey('status-pin'));
    expect(await type(tester, pin, '1234567'), '123456');
    expect(await type(tester, pin, '12ab34'), '1234');
  });

  testWidgets('walk-in phone: optional, 11 digits, digits only', (tester) async {
    await http.runWithClient(() async {
      await pump(tester, WalkInScreen(distribution: distribution()));
      await expectPhoneRules(tester, find.byKey(const Key('walk-in-phone')));
    }, () => FakeFamilyServer(_routes).client);
  });

  testWidgets('add phone later: 11 digits, digits only, validated', (tester) async {
    String? saved = 'not yet';
    await pump(tester, Builder(
      builder: (context) => TextButton(
        onPressed: () async => saved = await askPhone(context),
        child: const Text('open'),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    final field = find.byKey(const Key('ask-phone'));
    await expectPhoneRules(tester, field);
    await type(tester, field, '0917123');
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();
    expect(find.text('Must be 11 digits, e.g. 09171234567'), findsOneWidget);
    await type(tester, field, '09171234567');
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();
    expect(saved, '09171234567');
  });

  testWidgets('registration: the sitio list follows the barangay and is cleared on change', (tester) async {
    await http.runWithClient(() async {
      await pump(tester, const RegisterFamilyScreen());
      expect(find.text('Sitio'), findsNothing); // no barangay yet

      Future<void> pick(Finder dropdown, String item) async {
        await tester.tap(dropdown);
        await tester.pumpAndSettle();
        await tester.tap(find.text(item).last);
        await tester.pumpAndSettle();
      }

      await pick(find.byKey(const Key('family-barangay')), 'Banilad');
      final sitio = find.byWidgetPredicate((w) => w is DropdownButtonFormField<int> &&
          (w.key as ValueKey?)?.value.toString().startsWith('family-sitio') == true);
      await tester.tap(sitio);
      await tester.pumpAndSettle();
      expect(find.text('Banilad Sitio 1'), findsWidgets);
      expect(find.text('Banilad Sitio 10'), findsWidgets);
      expect(find.text('Looc Sitio 1'), findsNothing);
      await tester.tap(find.text('Banilad Sitio 3').last);
      await tester.pumpAndSettle();
      expect(find.text('Banilad Sitio 3'), findsOneWidget);

      await pick(find.byKey(const Key('family-barangay')), 'Looc');
      expect(find.text('Banilad Sitio 3'), findsNothing); // cleared
      await tester.tap(sitio);
      await tester.pumpAndSettle();
      expect(find.text('Looc Sitio 7'), findsWidgets);
      expect(find.text('Banilad Sitio 1'), findsNothing);
    }, () => FakeFamilyServer(_routes).client);
  });

  testWidgets('walk-in: the distribution\'s barangay only, and its sitios', (tester) async {
    await http.runWithClient(() async {
      await pump(tester, WalkInScreen(distribution: {...distribution(), 'barangay_name': 'Banilad'}));
      final barangay = tester.widget<DropdownButtonFormField<int>>(find.byKey(const Key('walk-in-barangay')));
      expect(barangay.onChanged, isNull); // fixed, never typed
      expect(find.text('Banilad'), findsOneWidget);
      await tester.tap(find.byKey(const Key('walk-in-sitio')));
      await tester.pumpAndSettle();
      expect(find.text('Banilad Sitio 10'), findsWidgets);
      expect(find.text('Looc Sitio 1'), findsNothing);
    }, () => FakeFamilyServer(_routes).client);
  });

  testWidgets('the rep filters Beneficiaries by a sitio of its barangay', (tester) async {
    Api.instance.role = Roles.barangay;
    final s = FakeFamilyServer(_routes);
    await http.runWithClient(() async {
      await pump(tester, const Scaffold(body: BeneficiariesView()));
      await tester.tap(find.byKey(const Key('beneficiaries-sitio')));
      await tester.pumpAndSettle();
      expect(find.text('Looc Sitio 1'), findsNothing);
      await tester.tap(find.text('Banilad Sitio 4').last);
      await tester.pumpAndSettle();
      expect(s.to('/beneficiaries', 'GET').last.url.queryParameters['sitio_id'], '104');
    }, () => s.client);
  });
}
