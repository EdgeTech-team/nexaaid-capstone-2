// Module 10: the rep scans a family's relief QR the same way CSWS Main Office
// scans a donation QR. The camera is replaced here (no camera in tests).
//  - only a BEN- reference is used; a donation QR or any other code is
//    refused before asking the server, saying what was scanned
//  - the release flow: "Scan family QR" opens the camera at once; a good
//    scan goes straight to the Check step; "Scan next family" scans again
//  - the Families tab: "Scan family QR" on top; with an Ongoing distribution
//    for that disaster the family opens in the release flow, otherwise its
//    record; an unknown family says so
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/core/m10_beneficiary_distribution/families_tab.dart';
import 'package:mobile/core/m10_beneficiary_distribution/family_scan.dart';
import 'package:mobile/core/m10_beneficiary_distribution/release_flow.dart';
import 'package:mobile/core/shared/api.dart';
import 'package:mobile/core/shared/design/design.dart';

import 'fake_family_server.dart';

void main() {
  setUpAll(() => AppTheme.useGoogleFonts = false);
  setUp(() {
    Api.instance.token = 'test-token';
    Api.instance.role = Roles.barangay;
  });
  tearDown(() {
    Api.instance.token = null;
    Api.instance.role = null;
    resetFamilyScanner();
  });

  /// The next codes the "camera" reads, in order (null = closed).
  List<String?> camera(List<String?> codes) {
    final left = [...codes];
    scanFamilyQr = (_) async => left.isEmpty ? null : left.removeAt(0);
    return left;
  }

  Future<void> pump(WidgetTester tester, Widget home) async {
    tester.view.physicalSize = const Size(800, 2000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(theme: AppTheme.light(), home: home));
    await tester.pumpAndSettle();
  }

  test('only a BEN- reference counts as a family QR', () {
    expect(familyReference('BEN-2026-000231'), 'BEN-2026-000231');
    expect(familyReference('  ben-2026-000231\n'), 'BEN-2026-000231');
    expect(familyReference('DON-1A2B3C4D'), isNull);
    expect(familyReference('https://example.com'), isNull);
    expect(notAFamilyQr('DON-1A2B'), contains('donation QR'));
    expect(notAFamilyQr('hello'), contains('not a NexaAid family QR'));
  });

  group('release flow', () {
    FakeFamilyServer server({List<Map>? rows}) => FakeFamilyServer((req) => switch (req.url.path) {
          '/distributions/5/find' => json(rows ?? [{...household, 'can_release': true, 'already_received': null}]),
          _ => null,
        });

    testWidgets('"Scan family QR" opens the camera at once and goes to Check', (tester) async {
      camera([' ben-2026-000007 ']);
      final s = server();
      await http.runWithClient(() async {
        await pump(tester, ReleaseFlowScreen(distribution: distribution(), autoScan: true));
        expect(s.to('/distributions/5/find', 'GET').single.url.queryParameters, {'ref': 'BEN-2026-000007'});
        expect(find.text('Give goods · Check'), findsOneWidget);
        expect(find.text('Lorna Tan'), findsOneWidget);
      }, () => s.client);
    });

    testWidgets('a donation QR is refused without asking the server', (tester) async {
      camera(['DON-1A2B3C4D']);
      final s = server();
      await http.runWithClient(() async {
        await pump(tester, ReleaseFlowScreen(distribution: distribution(), autoScan: true));
        expect(find.textContaining('That is a donation QR'), findsOneWidget);
        expect(s.requests, isEmpty);
        expect(find.text('Give goods · Find'), findsOneWidget);
      }, () => s.client);
    });

    testWidgets('a family not on this list says which reference was scanned', (tester) async {
      camera(['BEN-2026-000099']);
      final s = server(rows: []);
      await http.runWithClient(() async {
        await pump(tester, ReleaseFlowScreen(distribution: distribution(), autoScan: true));
        expect(find.textContaining('BEN-2026-000099 is not on this distribution\'s list'), findsOneWidget);
      }, () => s.client);
    });

    testWidgets('closing the camera leaves the Find step as it was', (tester) async {
      camera([null]);
      final s = server();
      await http.runWithClient(() async {
        await pump(tester, ReleaseFlowScreen(distribution: distribution(), autoScan: true));
        expect(find.text('Give goods · Find'), findsOneWidget);
        expect(s.requests, isEmpty);
      }, () => s.client);
    });

    testWidgets('a typed reference in any case is a reference, not a name', (tester) async {
      final s = server();
      await http.runWithClient(() async {
        await pump(tester, ReleaseFlowScreen(distribution: distribution()));
        await tester.enterText(find.byKey(const Key('release-search')), 'ben-2026-000007');
        await tester.tap(find.text('Search'));
        await tester.pumpAndSettle();
        expect(s.to('/distributions/5/find', 'GET').single.url.queryParameters, {'ref': 'BEN-2026-000007'});
      }, () => s.client);
    });
  });

  group('Families tab', () {
    final pendingRow = {...household, 'status': 'Pending'};

    FakeFamilyServer server({required List<Map> ongoing, List<Map>? list}) =>
        FakeFamilyServer((req) => switch ((req.method, req.url.path)) {
              ('GET', '/beneficiaries') => req.url.queryParameters['q'] != null
                  ? json(list ?? [pendingRow])
                  : json([pendingRow], 200, {'x-total-count': '1'}),
              ('GET', '/beneficiaries/counts') => json({'registered': 1, 'verified': 0}),
              ('GET', '/beneficiaries/7') => json(pendingRow),
              ('GET', '/auth/me') => json({'assigned_barangay_id': 1}),
              ('GET', '/lookups') => json({'barangays': [], 'sitios': []}),
              ('GET', '/distributions') => req.url.queryParameters['status'] == 'Ongoing'
                  ? json(ongoing)
                  : json(ongoing, 200, {'x-total-count': '${ongoing.length}'}),
              ('GET', '/distributions/5/find') => json([{...pendingRow, 'can_release': false,
                  'block_reason': 'Pending', 'already_received': null}]),
              _ => null,
            });

    testWidgets('the scan button is on top, like CSWS Receive', (tester) async {
      final s = server(ongoing: const []);
      await http.runWithClient(() async {
        await pump(tester, const Scaffold(body: FamiliesTab()));
        expect(find.byKey(const Key('scan-family-qr')), findsOneWidget);
        await tester.tap(find.text('Distribute'));
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('scan-family-qr')), findsOneWidget);
      }, () => s.client);
    });

    testWidgets('with an Ongoing distribution the family opens in the release flow', (tester) async {
      camera(['BEN-2026-000007']);
      final s = server(ongoing: [distribution()]);
      await http.runWithClient(() async {
        await pump(tester, const Scaffold(body: FamiliesTab()));
        await tester.tap(find.byKey(const Key('scan-family-qr')));
        await tester.pumpAndSettle();
        expect(s.to('/beneficiaries', 'GET').last.url.queryParameters['q'], 'BEN-2026-000007');
        final ongoing = s.to('/distributions', 'GET').last.url.queryParameters;
        expect((ongoing['report_id'], ongoing['status']), ('3', 'Ongoing'));
        expect(find.text('Give goods · Check'), findsOneWidget);
        expect(find.text('Not checked yet. Check both, then you can give the goods.'), findsOneWidget);
      }, () => s.client);
    });

    testWidgets('without one, the family\'s record opens (verify there)', (tester) async {
      camera(['BEN-2026-000007']);
      final s = server(ongoing: const []);
      await http.runWithClient(() async {
        await pump(tester, const Scaffold(body: FamiliesTab()));
        await tester.tap(find.byKey(const Key('scan-family-qr')));
        await tester.pumpAndSettle();
        expect(find.text('Verify'), findsOneWidget);
        expect(find.text('BEN-2026-000007 · #3 Flood - Barangay Test'), findsOneWidget);
      }, () => s.client);
    });

    testWidgets('an unknown family or a donation QR says so', (tester) async {
      camera(['BEN-2026-000099', 'DON-1A2B3C4D']);
      final s = server(ongoing: const [], list: const []);
      await http.runWithClient(() async {
        await pump(tester, const Scaffold(body: FamiliesTab()));
        await tester.tap(find.byKey(const Key('scan-family-qr')));
        await tester.pumpAndSettle();
        expect(find.text('No family with BEN-2026-000099 is registered in your barangay.'), findsOneWidget);
        final before = s.requests.length;
        await tester.tap(find.byKey(const Key('scan-family-qr')));
        await tester.pumpAndSettle();
        expect(find.textContaining('That is a donation QR'), findsOneWidget);
        expect(s.requests.where((r) => r.url.queryParameters['q'] != null).length, 1);
        expect(s.requests.length, greaterThanOrEqualTo(before));
      }, () => s.client);
    });
  });
}
