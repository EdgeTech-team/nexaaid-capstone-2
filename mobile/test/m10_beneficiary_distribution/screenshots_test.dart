// Module 10: screenshots of every new screen for the team and the panel.
//
// Not a check: it only runs when asked, and writes PNGs to
// docs/screenshots/m10/ (phone size, real Roboto font from the Flutter SDK):
//
//   flutter test test/m10_beneficiary_distribution/screenshots_test.dart --dart-define=SCREENSHOTS=true
//
// Golden files are not used on purpose: text renders slightly differently
// on each machine, so goldens would fail on teammates' laptops.
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/core/m10_beneficiary_distribution/beneficiaries_view.dart';
import 'package:mobile/core/m10_beneficiary_distribution/csws_family_screens.dart';
import 'package:mobile/core/m10_beneficiary_distribution/distribute_screens.dart';
import 'package:mobile/core/m10_beneficiary_distribution/distribution_report_screen.dart';
import 'package:mobile/core/m10_beneficiary_distribution/families_tab.dart';
import 'package:mobile/core/m10_beneficiary_distribution/family_common.dart';
import 'package:mobile/core/m10_beneficiary_distribution/family_public_screens.dart';
import 'package:mobile/core/m10_beneficiary_distribution/release_flow.dart';
import 'package:mobile/core/m9_dashboards/landing/landing_v2.dart';
import 'package:mobile/core/shared/api.dart';
import 'package:mobile/core/shared/design/design.dart';

import 'fake_family_server.dart';
import 'staff_screens_test.dart' show pendingReturn, report;

const _on = bool.fromEnvironment('SCREENSHOTS');
const _qr = 'iVBORw0KGgoAAAANSUhEUgAAASIAAAEiAQAAAAB1xeIbAAABh0lEQVR4nO2YS26EMBBEXwekLEHKAeYo+Go5Um4AR8kBRsJ7UGVhe0IyipIN4TPtBSDzJJeaosBt4vcxPP0BAqeccsopp/ZOWR41DC1YiGUmbKrr3FSdTl0PEF8wGhCxmgCwrXQ9EhWzx6X3fJVeg611nZmq72YaAXG9FZ36ibIQayz844qPSxXfF7frZvnlpmuv6k9BDWZm1oKFNDGn35ytdZ2aSr7/9LiIs+XXYEtdj0PllI85gdQDFpjd92tSSJLUA9BMQCOpbybUUynf3av6Y1Ol9qXYQCW6sRLdeLu7V/XHplJ16dKhuL1vsuPpvParUV99D/kpjJAehft+PSpX9zZS0vSNUvp47VenPvuYer1MQKxJ5t9W17mpRd5LY6VF8NB43q9KlZ5CbKF7A+s01xraaw2x/N7vVv2xqe99TA3tFbpxRjDX2krXI1IWqGQhPitf7UTXGam7PuYQDA2XCYZb5OxW/bGp/K3No+xrF5tb/9auRt33MReHCc97p5xyyqmTUB9d4exZsAnW8gAAAABJRU5ErkJggg==';
final _out = Directory('../docs/screenshots/m10');

Future<void> _fonts() async {
  final dir = '${Platform.environment['FLUTTER_ROOT'] ?? '${Platform.environment['HOME']}/flutter'}'
      '/bin/cache/artifacts/material_fonts';
  final roboto = FontLoader('Roboto');
  for (final f in ['Regular', 'Medium', 'Bold', 'Black', 'Light']) {
    roboto.addFont(File('$dir/Roboto-$f.ttf').readAsBytes().then((b) => ByteData.view(b.buffer)));
  }
  await roboto.load();
  // The reference numbers use 'monospace' (the phone's own); Roboto stands in.
  final mono = FontLoader('monospace')
    ..addFont(File('$dir/Roboto-Bold.ttf').readAsBytes().then((b) => ByteData.view(b.buffer)));
  await mono.load();
  final icons = FontLoader('MaterialIcons')
    ..addFont(File('$dir/MaterialIcons-Regular.otf').readAsBytes().then((b) => ByteData.view(b.buffer)));
  await icons.load();
}

final _shot = GlobalKey();

Future<void> _pump(WidgetTester tester, Widget home, {double height = 915}) async {
  tester.view.physicalSize = Size(412, height);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(RepaintBoundary(
    key: _shot,
    child: MaterialApp(debugShowCheckedModeBanner: false, theme: AppTheme.light(), home: home),
  ));
  await tester.pumpAndSettle();
}

Future<void> _save(WidgetTester tester, String name) async {
  // Images (the QR codes) decode outside the fake clock: give them real time.
  for (final e in find.byType(Image).evaluate()) {
    final img = e.widget as Image;
    await tester.runAsync(() => precacheImage(img.image, e));
  }
  await tester.pumpAndSettle();
  final boundary = _shot.currentContext!.findRenderObject()! as RenderRepaintBoundary;
  await tester.runAsync(() async {
    final image = await boundary.toImage(pixelRatio: 2);
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    _out.createSync(recursive: true);
    File('${_out.path}/$name.png').writeAsBytesSync(bytes!.buffer.asUint8List());
  });
}

http.Response? _routes(http.Request req) {
  final p = req.url.path;
  final m = req.method;
  final pendingDup = {
    ...household,
    'household_id': 8,
    'reference_no': 'BEN-2026-000008',
    'first_name': 'Lorna',
    'status': 'Pending',
    'flagged': true,
    'possible_duplicate_of': {'household_id': 7, 'reference_no': 'BEN-2026-000007', 'status': 'Verified',
        'first_name': 'Lorna', 'family_name': 'Tan'},
  };
  final rows = [
    household,
    pendingDup,
    {...household, 'household_id': 9, 'reference_no': 'BEN-2026-000009', 'first_name': 'Mario',
     'family_name': 'Go', 'status': 'Pending', 'member_count': 7},
    {...household, 'household_id': 10, 'reference_no': 'BEN-2026-000010', 'first_name': 'Nena',
     'family_name': 'Uy', 'status': 'Rejected', 'rejection_reason': 'Not a resident of the barangay'},
    {...household, 'household_id': 11, 'reference_no': 'BEN-2026-000011', 'first_name': 'Walk',
     'family_name': 'In', 'registered_at_distribution': true, 'phone': null, 'has_lookup_pin': true},
  ];
  return switch ((m, p)) {
    ('GET', '/lookups') => json({
        'barangays': [{'id': 1, 'name': 'Banilad'}],
        'sitios': [{'id': 1, 'name': 'Sitio Mahayag', 'barangay_id': 1}, {'id': 2, 'name': 'Sitio Lubi', 'barangay_id': 1}],
      }),
    ('GET', '/public/beneficiaries/reports') => json([
        {'report_id': 3, 'label': '#3 Flood - Banilad', 'created_at': '2026-12-01T00:00:00Z'},
      ]),
    ('POST', '/public/beneficiaries/status') => json({
        ...statusOut(),
        'qr_image_base64': _qr,
        'reference_no': 'BEN-2026-000231',
        'complaints': [
          {'reference_no': 'CP-2026-000004', 'complaint_type': 'Wrong quantity', 'status': 'Resolved',
           'created_at': '2026-12-02T06:00:00Z', 'resolution_note': 'The missing 2 kg was brought on Dec 3.'},
        ],
      }),
    ('GET', '/beneficiaries') => json(rows, 200, {'x-total-count': '5'}),
    ('GET', '/beneficiaries/counts') => json({'registered': 12, 'verified': 9, 'affected_families': 40}),
    ('GET', '/beneficiaries/8') => json(pendingDup),
    ('GET', '/distributions/5') => json(distribution()),
    ('GET', '/distributions/5/releases') => json([
        releaseOut(),
        {...releaseOut(), 'release_id': 21, 'release_no': 'RL-2026-000021', 'voided_at': '2026-12-02T03:30:00Z',
         'void_reason': 'Released to the wrong family'},
      ]),
    ('GET', '/distributions/5/find') => json([
        {...household, 'can_release': false, 'block_reason': null, 'already_received': alreadyReceived},
      ]),
    ('GET', '/distributions') => json([distribution(), {...distribution(status: 'Submitted'), 'distribution_id': 4,
        'delivery_id': 9, 'families_served': 31}], 200, {'x-total-count': '2'}),
    ('GET', '/distribution-returns') => json([pendingReturn], 200, {'x-total-count': '1'}),
    ('GET', '/beneficiary-complaints') => json([
        {'complaint_id': 2, 'reference_no': 'CP-2026-000002', 'complaint_type': 'Not received',
         'note': 'Our name was called but the rice ran out', 'status': 'Open', 'created_at': '2026-12-02T05:00:00Z',
         'resolution_note': null,
         'household': {'household_id': 7, 'reference_no': 'BEN-2026-000007', 'first_name': 'Lorna',
             'family_name': 'Tan', 'phone': '09171234567', 'barangay_name': 'Banilad'}},
      ], 200, {'x-total-count': '1'}),
    ('GET', '/dashboard/beneficiaries') => json({
        'families_served': 33, 'affected_families': 58, 'registered': 47, 'verified': 41,
        'per_event': [{'event_id': 1, 'event_name': 'Typhoon Ompong', 'families_served': 33, 'affected_families': 58}],
        'per_report': [
          {'report_id': 3, 'report_label': '#3 Flood - Banilad', 'registered': 12, 'verified': 9,
           'families_served': 2, 'affected_families': 40, 'label': '2 of 40 families served'},
          {'report_id': 4, 'report_label': '#4 Flood - Looc', 'registered': 35, 'verified': 32,
           'families_served': 31, 'affected_families': 18, 'label': '31 of 18 families served'},
        ],
      }),
    ('GET', '/donations/mine') => json({
        'families_reached': [
          {'barangay_id': 1, 'barangay_name': 'Banilad', 'families': 31,
           'message': 'A delivery carrying your donation reached 31 families in Banilad.'},
        ],
      }),
    _ => null,
  };
}

void main() {
  setUpAll(() async {
    AppTheme.useGoogleFonts = false;
    if (_on) await _fonts();
  });
  setUp(() => Api.instance.token = 'test-token');
  tearDown(() {
    Api.instance.token = null;
    Api.instance.role = null;
  });

  void shot(String name, Future<void> Function(WidgetTester) body) =>
      testWidgets(name, (tester) => http.runWithClient(() => body(tester), () => FakeFamilyServer(_routes).client),
          skip: !_on);

  shot('01 landing family entries', (tester) async {
    await _pump(tester, Scaffold(
      backgroundColor: AppColors.harborDeep,
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: LandingHeroBanner(
          reports: const [], loading: false, onLogIn: () {}, onCreateAccount: () {}, onDonateAsGuest: () {},
          onDonate: (_) {}, onOpen: (_) {}, onRegisterFamily: () {}, onCheckFamilyStatus: () {},
        ),
      ),
    ), height: 1300);
    await _save(tester, '01_landing_family_entries');
  });

  shot('02 register your family', (tester) async {
    await _pump(tester, const RegisterFamilyScreen(), height: 1900);
    await tester.tap(find.byKey(const Key('family-barangay')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Banilad').last);
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextFormField, 'First name'), 'Lorna');
    await tester.enterText(find.widgetWithText(TextFormField, 'Family name'), 'Tan');
    await tester.enterText(find.widgetWithText(TextFormField, 'Phone number'), '0917 123 4567');
    await tester.enterText(find.widgetWithText(TextFormField, 'How many people in your family?'), '5');
    await _save(tester, '02_register_your_family');
  });

  shot('03 family registered', (tester) async {
    await _pump(tester, const FamilyRegisteredScreen(result: {
      'reference_no': 'BEN-2026-000231', 'status': 'Pending', 'qr_image_base64': _qr,
    }), height: 1100);
    await _save(tester, '03_family_registered_qr');
  });

  shot('04 check status', (tester) async {
    await _pump(tester, const CheckStatusScreen(reference: 'BEN-2026-000231'));
    await _save(tester, '04_check_my_relief_status');
    await tester.enterText(find.widgetWithText(TextFormField, 'Phone number'), '09171234567');
    await tester.tap(find.text('Check'));
    await tester.pumpAndSettle();
    tester.view.physicalSize = const Size(412, 1700);
    await tester.pumpAndSettle();
    await _save(tester, '05_relief_status_result');
  });

  shot('06 beneficiaries', (tester) async {
    Api.instance.role = Roles.barangay;
    await _pump(tester, const Scaffold(body: SafeArea(child: FamiliesTab())), height: 1100);
    await _save(tester, '06_rep_beneficiaries_list');
    await tester.tap(find.text('Lorna Tan').at(1));
    await tester.pumpAndSettle();
    await _save(tester, '07_rep_household_possible_duplicate');
  });

  shot('08 distribution', (tester) async {
    Api.instance.role = Roles.barangay;
    await _pump(tester, const DistributionScreen(id: 5), height: 1500);
    await _save(tester, '08_rep_distribution_stock_pack');
  });

  shot('09 release flow', (tester) async {
    Api.instance.role = Roles.barangay;
    await _pump(tester, ReleaseFlowScreen(distribution: distribution()));
    await tester.enterText(find.byKey(const Key('release-search')), 'Tan');
    await tester.tap(find.text('Search'));
    await tester.pumpAndSettle();
    await _save(tester, '09_release_1_find');
    await tester.tap(find.text('Lorna Tan'));
    await tester.pumpAndSettle();
    await _save(tester, '10_release_2_check_already_received');
    await tester.tap(find.text('Next').last);
    await tester.pumpAndSettle();
    await _save(tester, '11_release_override_needs_reason');
    await tester.enterText(find.byType(TextFormField).last, 'Family of 12, approved by the captain');
    await tester.tap(find.text('Give again'));
    await tester.pumpAndSettle();
    await _save(tester, '12_release_3_receiver');
    await tester.tap(find.text('Next').last);
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('qty-1')), '25');
    await tester.pump();
    await _save(tester, '13_release_4_items_over_balance');
    await tester.enterText(find.byKey(const Key('qty-1')), '5');
    await tester.pump();
    await tester.tap(find.text('Next').last);
    await tester.pumpAndSettle();
    await tester.drag(find.byKey(const Key('release-signature')), const Offset(180, 20));
    await tester.drag(find.byKey(const Key('release-signature')), const Offset(-60, 30));
    await tester.pump();
    await _save(tester, '14_release_5_signature');
  });

  shot('15 release done', (tester) async {
    await _pump(tester, Builder(builder: (context) => Scaffold(
      appBar: AppBar(title: const Text('Give goods · Done')),
      body: ListView(padding: Space.page, children: const [
        Icon(Icons.check_circle, color: AppColors.success, size: 56),
        Text('Goods given', textAlign: TextAlign.center, style: TextStyle(fontSize: 22)),
        Gaps.v8,
        ReferenceText('RL-2026-000022'),
        Text('Lorna Tan · 5 kg Rice, 4 cans Canned Goods', textAlign: TextAlign.center),
      ]),
    )));
    await _save(tester, '15_release_6_done');
  });

  shot('16 walk-in and PIN', (tester) async {
    Api.instance.role = Roles.barangay;
    await _pump(tester, WalkInScreen(distribution: distribution()), height: 1300);
    await _save(tester, '16_rep_walk_in');
    await _pump(tester, Builder(builder: (context) => Scaffold(body: Center(child: TextButton(
      onPressed: () => showPinOnce(context, 'BEN-2026-000240', '048213'), child: const Text('open'))))));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    await _save(tester, '17_rep_walk_in_pin_once');
  });

  shot('18 report rep', (tester) async {
    Api.instance.role = Roles.barangay;
    final s = FakeFamilyServer((req) => req.url.path == '/distributions/5/report' ? json(report()) : _routes(req));
    await http.runWithClient(() async {
      await _pump(tester, const DistributionReportScreen(id: 5), height: 1900);
      await tester.tap(find.text('Return to CSWS'));
      await tester.pumpAndSettle();
      await _save(tester, '18_rep_distribution_report');
    }, () => s.client);
  });

  shot('19 report csws', (tester) async {
    Api.instance.role = Roles.cswsMain;
    final s = FakeFamilyServer((req) => req.url.path == '/distributions/4/report'
        ? json({...report(status: 'Submitted', leftoverAction: 'Return to CSWS', ret: pendingReturn),
            'remarks': 'Distribution at the covered court; 10 kg rice left.'})
        : _routes(req));
    await http.runWithClient(() async {
      await _pump(tester, const DistributionReportScreen(id: 4), height: 1900);
      await _save(tester, '19_csws_review_report');
    }, () => s.client);
  });

  shot('20 csws dashboard section', (tester) async {
    Api.instance.role = Roles.cswsMain;
    await _pump(tester, const Scaffold(body: SingleChildScrollView(padding: EdgeInsets.all(16),
      child: CswsFamiliesSection(data: {
        'families_served': 33, 'affected_families': 58, 'returns_pending': 1, 'open_complaints': 1,
        'distributions_to_review': 1,
        'per_barangay': [
          {'barangay_id': 1, 'barangay_name': 'Banilad', 'families_served': 2, 'affected_families': 40},
          {'barangay_id': 2, 'barangay_name': 'Looc', 'families_served': 31, 'affected_families': 18},
        ],
        'per_event': [{'event_id': 1, 'event_name': 'Typhoon Ompong', 'families_served': 33, 'affected_families': 58}],
      }))), height: 1100);
    await _save(tester, '20_csws_dashboard_families');
  });

  shot('21 csws lists', (tester) async {
    Api.instance.role = Roles.cswsMain;
    await _pump(tester, const DistributionReviewsScreen());
    await _save(tester, '21_csws_distribution_reviews');
    await _pump(tester, const ReturnsScreen());
    await _save(tester, '22_csws_returns_to_confirm');
    await tester.tap(find.text('Confirm returned goods'));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextField, 'Rice counted (kg)'), '18');
    await tester.tap(find.text('Confirm'));
    await tester.pumpAndSettle();
    await _save(tester, '23_csws_return_count_needs_reason');
    await _pump(tester, const ComplaintsScreen());
    await _save(tester, '24_csws_family_complaints');
  });

  shot('25 unit and donor', (tester) async {
    Api.instance.role = Roles.cswsUnit;
    await _pump(tester, const Scaffold(body: SingleChildScrollView(padding: EdgeInsets.all(16),
        child: BeneficiaryCountsSection())));
    await _save(tester, '25_disaster_unit_counts');
    await _pump(tester, const Scaffold(body: Padding(padding: EdgeInsets.all(16), child: FamiliesReachedLines())),
        height: 300);
    await _save(tester, '26_donor_my_giving_line');
  });

  shot('27 beneficiaries read-only', (tester) async {
    Api.instance.role = Roles.cswsMain;
    await _pump(tester, const Scaffold(body: SafeArea(child: BeneficiariesView())));
    await _save(tester, '27_csws_beneficiaries_read_only');
  });
}
