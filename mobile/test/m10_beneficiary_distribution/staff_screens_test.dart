// Module 10 staff screens.
//  - Families tab: the "new families registered" notification opens
//    Beneficiaries on that report, Pending only; Verify sends the action
//  - Distribution report: the rep needs a leftover choice while stock is
//    left; after "Needs clarification" the CSWS question shows; CSWS Main
//    Office accepts or asks (note required); Resume for held leftovers
//  - Returns: a different count needs a reason
//  - Complaints: CSWS resolves with a note
//  - Disaster Unit dashboard section: counts only
//  - Donor My giving: "A delivery carrying your donation reached N families"
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/core/m10_beneficiary_distribution/csws_family_screens.dart';
import 'package:mobile/core/m10_beneficiary_distribution/distribution_report_screen.dart';
import 'package:mobile/core/m10_beneficiary_distribution/families_tab.dart';
import 'package:mobile/core/m10_beneficiary_distribution/family_common.dart';
import 'package:mobile/core/shared/api.dart';
import 'package:mobile/core/shared/design/design.dart';
import 'package:mobile/core/shared/home_nav.dart';

import 'fake_family_server.dart';

Map<String, dynamic> report({
  String status = 'Ongoing',
  int leftover = 10,
  String? leftoverAction,
  String? note,
  Map? ret,
}) => {
  ...distribution(status: status),
  'items': distribution()['stock'],
  'leftover_total': leftover,
  'walk_ins': 1,
  'walk_in_list': [
    {'household_id': 11, 'reference_no': 'BEN-2026-000011', 'first_name': 'Ben', 'family_name': 'Uy',
     'sitio_name': 'Sitio Test', 'has_id_photo': false, 'no_id_reason': 'ID lost in the flood',
     'status': 'Verified'},
  ],
  'warnings': ['1 walk-in had no ID photo.'],
  'extra_care_served': 0,
  'hold_until': null,
  'proxies': 2,
  'overrides': [
    {'release_no': 'RL-2026-000030', 'household_reference_no': 'BEN-2026-000009',
     'reason': 'Family of 12', 'released_at': '2026-12-02T03:00:00Z'},
  ],
  'void_count': 1,
  'voids': [
    {'release_no': 'RL-2026-000031', 'household_reference_no': 'BEN-2026-000010',
     'reason': 'Wrong family', 'voided_at': '2026-12-02T04:00:00Z'},
  ],
  'not_served': [
    {'household_id': 12, 'reference_no': 'BEN-2026-000012', 'first_name': 'Cris',
     'family_name': 'Lim', 'sitio_name': 'Sitio Test'},
  ],
  'remarks': null,
  'has_proof_photo': false,
  'leftover_action': leftoverAction,
  'submitted_at': null,
  'submitted_by': null,
  'reviewed_at': null,
  'reviewed_by': null,
  'review_note': note,
  'return': ret,
};

const pendingReturn = {
  'return_id': 3,
  'distribution_id': 5,
  'report_id': 3,
  'status': 'Pending',
  'label': 'Return pending',
  'created_at': '2026-12-02T05:00:00Z',
  'confirmed_at': null,
  'confirmed_by': null,
  'items': [
    {'item_id': 1, 'item_name': 'Rice', 'unit': 'kg', 'expected_quantity': 20,
     'counted_quantity': null, 'discrepancy_reason': null},
  ],
};

void main() {
  setUpAll(() => AppTheme.useGoogleFonts = false);
  setUp(() => Api.instance.token = 'test-token');
  tearDown(() {
    Api.instance.token = null;
    Api.instance.role = null;
  });

  Future<void> pump(WidgetTester tester, Widget home) async {
    tester.view.physicalSize = const Size(900, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(theme: AppTheme.light(), home: Scaffold(body: home)));
    await tester.pumpAndSettle();
  }

  Future<void> tapText(WidgetTester tester, String text) async {
    await tester.ensureVisible(find.text(text).last);
    await tester.tap(find.text(text).last);
    await tester.pumpAndSettle();
  }

  testWidgets('the notification opens Beneficiaries on that report, Pending; Verify works', (tester) async {
    Api.instance.role = Roles.barangay;
    final pending = {...household, 'status': 'Pending', 'verified_at': null};
    final s = FakeFamilyServer((req) => switch ((req.method, req.url.path)) {
          ('GET', '/beneficiaries') => json([pending], 200, {'x-total-count': '1'}),
          ('GET', '/beneficiaries/counts') => json({'registered': 12, 'verified': 9, 'affected_families': 40}),
          ('GET', '/beneficiaries/7') => json(pending),
          ('POST', '/beneficiaries/7/verify') => json(household),
          _ => null,
        });
    await http.runWithClient(() async {
      HomeNav.open(const HomeTarget('Families', view: 'pending', id: 3));
      await pump(tester, const FamiliesTab());
      final q = s.to('/beneficiaries', 'GET').first.url.queryParameters;
      expect(q['status'], 'Pending');
      expect(q['report_id'], '3');
      expect(find.text('Registered 12'), findsOneWidget);
      expect(find.text('Affected families 40'), findsOneWidget);
      expect(find.text('Lorna Tan'), findsOneWidget);

      await tester.tap(find.text('Lorna Tan'));
      await tester.pumpAndSettle();
      await tapText(tester, 'Verify');
      // A dialog with the two checks; Verify stays off until both are ticked.
      expect(find.text('Verify this family?'), findsOneWidget);
      expect(s.to('/beneficiaries/7/verify'), isEmpty);
      await tester.tap(find.byKey(const Key('verify-identity')));
      await tester.pump();
      final inDialog = find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, 'Verify'));
      expect(tester.widget<FilledButton>(inDialog).onPressed, isNull);
      await tester.tap(find.byKey(const Key('verify-lives-here')));
      await tester.pump();
      await tester.tap(inDialog);
      await tester.pumpAndSettle();
      expect(s.body('/beneficiaries/7/verify'), {'identity_checked': true, 'lives_in_area': true});
      await tester.pump(const Duration(seconds: 6));
      await tester.pumpAndSettle();
    }, () => s.client);
  });

  testWidgets('submitting needs a leftover choice while stock is left', (tester) async {
    Api.instance.role = Roles.barangay;
    final s = FakeFamilyServer((req) => switch ((req.method, req.url.path)) {
          ('GET', '/distributions/5/report') => json(report()),
          ('POST', '/distributions/5/submit') =>
            json(report(status: 'Submitted', leftoverAction: 'Return to CSWS', ret: pendingReturn)),
          _ => null,
        });
    await http.runWithClient(() async {
      await pump(tester, const DistributionReportScreen(id: 5));
      expect(find.text('2 of 40 families served'), findsOneWidget);
      expect(find.text('Walk-ins 1'), findsOneWidget);
      expect(find.textContaining('Given again RL-2026-000030 (BEN-2026-000009): Family of 12'), findsOneWidget);
      expect(find.textContaining('Cancelled RL-2026-000031: Wrong family'), findsOneWidget);
      expect(find.text('Given again 1'), findsOneWidget);
      expect(find.text('Cancelled 1'), findsOneWidget);
      // Plain warnings and the walk-in list from the server.
      expect(find.text('1 walk-in had no ID photo.'), findsOneWidget);
      expect(find.textContaining('Ben Uy · BEN-2026-000011 · Sitio Test · No ID: ID lost in the flood'),
          findsOneWidget);
      expect(find.textContaining('Cris Lim · BEN-2026-000012'), findsOneWidget);
      final send = find.widgetWithText(AppButton, 'Finish and send to CSWS');
      await tester.ensureVisible(send);
      expect(tester.widget<AppButton>(send).onPressed, isNull);

      await tapText(tester, 'Return to CSWS');
      await tester.enterText(find.widgetWithText(TextFormField, 'Remarks'), 'Done at the covered court');
      await tapText(tester, 'Finish and send to CSWS');
      expect(s.body('/distributions/5/submit'),
          {'remarks': 'Done at the covered court', 'leftover_action': 'Return to CSWS'});
      expect(find.text('Return pending'), findsOneWidget);
      await tester.pump(const Duration(seconds: 6));
      await tester.pumpAndSettle();
    }, () => s.client);
  });

  testWidgets('after Needs clarification the rep sees the question and sends again', (tester) async {
    Api.instance.role = Roles.barangay;
    final s = FakeFamilyServer((req) => req.url.path == '/distributions/5/report'
        ? json(report(status: 'Needs clarification', leftoverAction: 'Held for next round',
            note: 'Attach the attendance sheet photo'))
        : null);
    await http.runWithClient(() async {
      await pump(tester, const DistributionReportScreen(id: 5));
      expect(find.text('CSWS asks: Attach the attendance sheet photo'), findsOneWidget);
      expect(find.text('Send the report again'), findsOneWidget);
    }, () => s.client);
  });

  testWidgets('CSWS Main Office accepts, or asks with a required note', (tester) async {
    Api.instance.role = Roles.cswsMain;
    final s = FakeFamilyServer((req) => switch ((req.method, req.url.path)) {
          ('GET', '/distributions/5/report') => json(report(status: 'Submitted', leftoverAction: 'Held for next round')),
          ('POST', '/distributions/5/review') => json(report(status: 'Needs clarification', note: 'Why?')),
          _ => null,
        });
    await http.runWithClient(() async {
      await pump(tester, const DistributionReportScreen(id: 5));
      expect(find.text('Accept report'), findsOneWidget);
      expect(find.text('Finish and send to CSWS'), findsNothing);
      await tapText(tester, 'Needs clarification');
      await tester.tap(find.text('Send'));
      await tester.pumpAndSettle();
      expect(find.text('Required'), findsOneWidget);
      await tester.enterText(find.byType(TextFormField).last, 'Why is rice left over?');
      await tester.tap(find.text('Send'));
      await tester.pumpAndSettle();
      expect(s.body('/distributions/5/review'),
          {'decision': 'Needs clarification', 'note': 'Why is rice left over?'});
      await tester.pump(const Duration(seconds: 6));
      await tester.pumpAndSettle();
    }, () => s.client);
  });

  testWidgets('Resume shows only for accepted, held leftovers', (tester) async {
    Api.instance.role = Roles.barangay;
    final s = FakeFamilyServer((req) => switch ((req.method, req.url.path)) {
          ('GET', '/distributions/5/report') => json(report(status: 'Accepted', leftoverAction: 'Held for next round')),
          ('POST', '/distributions/5/resume') => json(report()),
          _ => null,
        });
    await http.runWithClient(() async {
      await pump(tester, const DistributionReportScreen(id: 5));
      await tapText(tester, 'Resume: give out the held leftovers');
      expect(s.to('/distributions/5/resume'), hasLength(1));
      await tester.pump(const Duration(seconds: 6));
      await tester.pumpAndSettle();
    }, () => s.client);
  });

  testWidgets('confirming a return: a different count needs a reason', (tester) async {
    Api.instance.role = Roles.cswsMain;
    final s = FakeFamilyServer((req) => switch ((req.method, req.url.path)) {
          ('GET', '/distribution-returns') => json([pendingReturn], 200, {'x-total-count': '1'}),
          ('POST', '/distribution-returns/3/confirm') =>
            json({...pendingReturn, 'status': 'Confirmed', 'label': 'Returned'}),
          _ => null,
        });
    await http.runWithClient(() async {
      await pump(tester, const ReturnsScreen());
      expect(find.text('Return pending'), findsWidgets);
      await tapText(tester, 'Confirm returned goods');
      await tester.enterText(find.widgetWithText(TextField, 'Rice counted (kg)'), '18');
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(find.text('Give a reason for Rice: the count is different.'), findsOneWidget);
      expect(s.to('/distribution-returns/3/confirm'), isEmpty);
      await tester.enterText(find.widgetWithText(TextField, 'Reason if different'), '2 kg wet');
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      expect(s.body('/distribution-returns/3/confirm'), {
        'items': [
          {'item_id': 1, 'counted_quantity': 18, 'reason': '2 kg wet'},
        ],
      });
      await tester.pump(const Duration(seconds: 6));
      await tester.pumpAndSettle();
    }, () => s.client);
  });

  testWidgets('CSWS resolves a family complaint with a note', (tester) async {
    Api.instance.role = Roles.cswsMain;
    final complaint = {
      'complaint_id': 2,
      'reference_no': 'CP-2026-000002',
      'complaint_type': 'Not received',
      'note': 'Nothing came',
      'status': 'Open',
      'created_at': '2026-12-02T05:00:00Z',
      'resolution_note': null,
      'household': {
        'household_id': 7, 'reference_no': 'BEN-2026-000007', 'first_name': 'Lorna',
        'family_name': 'Tan', 'phone': '09171234567', 'barangay_name': 'Barangay Test',
      },
    };
    final s = FakeFamilyServer((req) => switch ((req.method, req.url.path)) {
          ('GET', '/beneficiary-complaints') => json([complaint], 200, {'x-total-count': '1'}),
          ('POST', '/beneficiary-complaints/2/resolve') => json({...complaint, 'status': 'Resolved'}),
          _ => null,
        });
    await http.runWithClient(() async {
      await pump(tester, const ComplaintsScreen());
      expect(s.to('/beneficiary-complaints', 'GET').first.url.queryParameters['status'], 'Open');
      expect(find.textContaining('Lorna Tan · BEN-2026-000007'), findsOneWidget);
      await tapText(tester, 'Resolve');
      await tester.enterText(find.byType(TextFormField).last, 'Rice brought to the family');
      await tester.tap(find.text('Resolve').last);
      await tester.pumpAndSettle();
      expect(s.body('/beneficiary-complaints/2/resolve'), {'resolution_note': 'Rice brought to the family'});
      await tester.pump(const Duration(seconds: 6));
      await tester.pumpAndSettle();
    }, () => s.client);
  });

  testWidgets('Disaster Unit section: counts only', (tester) async {
    Api.instance.role = Roles.cswsUnit;
    final s = FakeFamilyServer((req) => req.url.path == '/dashboard/beneficiaries'
        ? json({
            'families_served': 3, 'affected_families': 18, 'registered': 5, 'verified': 4, 'label': '3 of 18 families served',
            'per_event': [
              {'event_id': 1, 'event_name': 'Typhoon Ompong', 'families_served': 3, 'affected_families': 18},
            ],
            'per_report': [
              {'report_id': 3, 'report_label': '#3 Flood - Barangay Test', 'registered': 4, 'verified': 3,
               'families_served': 2, 'affected_families': 10, 'label': '2 of 10 families served'},
            ],
          })
        : null);
    await http.runWithClient(() async {
      await pump(tester, const SingleChildScrollView(child: BeneficiaryCountsSection()));
      expect(find.text('3 of 18 families served'), findsWidgets);
      expect(find.text('Typhoon Ompong'), findsOneWidget);
      expect(find.text('2 of 10 families served'), findsOneWidget);
      expect(find.textContaining('BEN-'), findsNothing);
    }, () => s.client);
  });

  testWidgets('donor My giving line', (tester) async {
    final s = FakeFamilyServer((req) => req.url.path == '/donations/mine'
        ? json({
            'families_reached': [
              {'barangay_id': 1, 'barangay_name': 'Banilad', 'families': 3,
               'message': 'A delivery carrying your donation reached 3 families in Banilad.'},
            ],
          })
        : null);
    await http.runWithClient(() async {
      await pump(tester, const FamiliesReachedLines());
      expect(find.text('A delivery carrying your donation reached 3 families in Banilad.'), findsOneWidget);
    }, () => s.client);
    expect(jsonEncode(const {}), '{}');
  });
}
