// Module 10: giving goods to a family, one screen per step.
//  - find by BEN- number -> check -> receiver -> items (family pack, live
//    balance) -> signature -> done with the release number
//  - already received from this delivery: a warning dialog that needs a
//    reason; the reason goes out as override_reason
//  - the server's 409 "already received" opens the same dialog
//  - more than what is left cannot go on; Pending needs "verify now";
//    Rejected and possible duplicates are blocked
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/core/m10_beneficiary_distribution/family_scan.dart';
import 'package:mobile/core/m10_beneficiary_distribution/release_flow.dart';
import 'package:mobile/core/shared/api.dart';
import 'package:mobile/core/shared/design/design.dart';

import 'fake_family_server.dart';

Map<String, dynamic> found({
  String status = 'Verified',
  bool flagged = false,
  Map? received,
  String? block,
}) => {
  ...household,
  'status': status,
  'flagged': flagged,
  'rejection_reason': status == 'Rejected' ? 'Not a resident' : null,
  'can_release': block == null && received == null,
  'block_reason': block,
  'already_received': received,
};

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

  Future<void> pump(WidgetTester tester, {Map? dist}) async {
    tester.view.physicalSize = const Size(800, 2000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.light(),
      home: ReleaseFlowScreen(distribution: dist ?? distribution()),
    ));
    await tester.pumpAndSettle();
  }

  Future<void> findByRef(WidgetTester tester) async {
    await tester.enterText(find.byKey(const Key('release-search')), 'BEN-2026-000007');
    await tester.tap(find.text('Search'));
    await tester.pumpAndSettle();
  }

  Future<void> next(WidgetTester tester, [String label = 'Next']) async {
    await tester.ensureVisible(find.text(label).last);
    await tester.tap(find.text(label).last);
    await tester.pumpAndSettle();
  }

  Future<void> signAndSave(WidgetTester tester) async {
    await tester.ensureVisible(find.byKey(const Key('release-signature')));
    await tester.drag(find.byKey(const Key('release-signature')), const Offset(150, 10));
    await tester.pump();
    await tester.ensureVisible(find.text('Save release'));
    await tester.runAsync(() async {
      await tester.tap(find.text('Save release'));
      for (var i = 0; i < 20; i++) {
        await Future<void>.delayed(const Duration(milliseconds: 50));
      }
    });
    await tester.pumpAndSettle();
  }

  FakeFamilyServer server(Map Function() findRow, {http.Response Function(http.Request)? release}) =>
      FakeFamilyServer((req) => switch (req.url.path) {
            '/distributions/5/find' => json([findRow()]),
            '/uploads' => json({'file_id': 'sig-1', 'url': '/uploads/sig-1', 'content_type': 'image/png'}, 201),
            '/distributions/5/releases' => release?.call(req) ?? json(releaseOut(), 201),
            _ => null,
          });

  testWidgets('the whole flow: find, check, receiver, pack items, sign, release number', (tester) async {
    final s = server(() => found());
    await http.runWithClient(() async {
      await pump(tester);
      expect(find.text('Scan family QR'), findsOneWidget);
      await findByRef(tester);
      expect(s.to('/distributions/5/find', 'GET').single.url.queryParameters, {'ref': 'BEN-2026-000007'});

      // Check: verified, nothing to warn about.
      expect(find.text('Checked. You can give the goods.'), findsOneWidget);
      await next(tester);
      // Receiver: the head by default; the allowed claimant is offered.
      expect(find.text('Lorna Tan (family head)'), findsOneWidget);
      expect(find.text('Pedro Tan (Son)'), findsOneWidget);
      await next(tester);
      // Items: the family pack is filled in, with what is left.
      expect(find.text('20 left'), findsOneWidget);
      await next(tester);
      await signAndSave(tester);

      expect(s.to('/uploads'), hasLength(1));
      final body = s.body('/distributions/5/releases');
      expect(body['household_id'], 7);
      expect(body['receiver_type'], 'Head');
      expect(body['signature_file_id'], 'sig-1');
      expect(body['items'], [
        {'item_id': 1, 'quantity': 5},
        {'item_id': 2, 'quantity': 4},
      ]);
      expect(body.containsKey('override_reason'), isFalse);
      expect(find.text('Goods given'), findsOneWidget);
      expect(find.text('RL-2026-000022'), findsOneWidget);

      // "Scan next family" opens the camera again: the next family goes
      // straight to the Check step, with the family pack filled in again.
      scanFamilyQr = (_) async => 'BEN-2026-000007';
      await tester.ensureVisible(find.text('Scan next family'));
      await tester.tap(find.text('Scan next family'));
      await tester.pumpAndSettle();
      expect(find.text('Give goods · Check'), findsOneWidget);
      expect(find.text('Find next family by name'), findsNothing);
    }, () => s.client);
  });

  testWidgets('already received: a warning that needs a reason, sent as override_reason', (tester) async {
    final s = server(() => found(received: alreadyReceived),
        release: (req) => json(releaseOut(override: true, reason: 'Family of 12'), 201));
    await http.runWithClient(() async {
      await pump(tester);
      await findByRef(tester);
      expect(find.textContaining('Already received from this delivery: RL-2026-000021'), findsOneWidget);
      await next(tester);
      expect(find.text('This family already received goods'), findsOneWidget);
      // No reason: it does not go on.
      await tester.tap(find.text('Give again'));
      await tester.pumpAndSettle();
      expect(find.text('Required'), findsOneWidget);
      await tester.enterText(find.byType(TextFormField).last, 'Family of 12');
      await tester.tap(find.text('Give again'));
      await tester.pumpAndSettle();
      await next(tester); // receiver
      await next(tester); // items
      await signAndSave(tester);
      expect(s.body('/distributions/5/releases')['override_reason'], 'Family of 12');
      expect(find.text('Goods given'), findsOneWidget);
    }, () => s.client);
  });

  testWidgets('the server\'s 409 opens the same override dialog and resends', (tester) async {
    var calls = 0;
    final s = server(() => found(), release: (req) {
      calls++;
      if (calls == 1) {
        return json({
          'detail': {
            'message': 'This household already received goods from this delivery.',
            'already_received': alreadyReceived,
          },
        }, 409);
      }
      return json(releaseOut(override: true, reason: 'Second round'), 201);
    });
    await http.runWithClient(() async {
      await pump(tester);
      await findByRef(tester);
      await next(tester);
      await next(tester);
      await next(tester);
      await signAndSave(tester);
      expect(find.text('This family already received goods'), findsOneWidget);
      await tester.enterText(find.byType(TextFormField).last, 'Second round');
      await tester.runAsync(() async {
        await tester.tap(find.text('Give again'));
        await Future<void>.delayed(const Duration(milliseconds: 300));
      });
      await tester.pumpAndSettle();
      final sent = s.to('/distributions/5/releases').toList();
      expect(sent, hasLength(2));
      expect(jsonDecode(sent.last.body)['override_reason'], 'Second round');
      // The same signature upload is used again, not a second one.
      expect(s.to('/uploads'), hasLength(1));
      expect(find.text('RL-2026-000022'), findsOneWidget);
    }, () => s.client);
  });

  testWidgets('never more than what is left', (tester) async {
    final s = server(() => found());
    await http.runWithClient(() async {
      await pump(tester, dist: distribution(riceLeft: 3));
      await findByRef(tester);
      await next(tester);
      await next(tester);
      // The pack asks 5 kg; only 3 are left.
      expect(find.text('Only 3 kg of Rice left.'), findsOneWidget);
      final nextButton = tester.widget<AppButton>(find.widgetWithText(AppButton, 'Next'));
      expect(nextButton.onPressed, isNull);
      await tester.enterText(find.byKey(const Key('qty-1')), '3');
      await tester.pump();
      expect(find.text('Only 3 kg of Rice left.'), findsNothing);
      expect(tester.widget<AppButton>(find.widgetWithText(AppButton, 'Next')).onPressed, isNotNull);
    }, () => s.client);
  });

  testWidgets('Pending needs "verify now"; it goes out as verify_now', (tester) async {
    final s = server(() => found(status: 'Pending', block: 'Pending'));
    await http.runWithClient(() async {
      await pump(tester);
      await findByRef(tester);
      expect(find.text('Not checked yet. Look at their ID, then verify them now.'), findsOneWidget);
      expect(tester.widget<AppButton>(find.widgetWithText(AppButton, 'Next')).onPressed, isNull);
      await tester.tap(find.byKey(const Key('verify-now')));
      await tester.pump();
      await next(tester);
      await next(tester);
      await next(tester);
      await signAndSave(tester);
      expect(s.body('/distributions/5/releases')['verify_now'], true);
    }, () => s.client);
  });

  testWidgets('Rejected and possible duplicates are blocked', (tester) async {
    var row = found(status: 'Rejected', block: 'Rejected');
    final s = server(() => row);
    await http.runWithClient(() async {
      await pump(tester);
      await findByRef(tester);
      expect(find.text('Not accepted: Not a resident'), findsOneWidget);
      expect(tester.widget<AppButton>(find.widgetWithText(AppButton, 'Next')).onPressed, isNull);

      row = found(status: 'Pending', flagged: true, block: 'duplicate');
      await tester.tap(find.text('Back'));
      await tester.pumpAndSettle();
      await findByRef(tester);
      expect(find.textContaining('Possible duplicate. Resolve it in Beneficiaries first'), findsOneWidget);
      expect(tester.widget<AppButton>(find.widgetWithText(AppButton, 'Next')).onPressed, isNull);
      expect(s.to('/distributions/5/releases'), isEmpty);
    }, () => s.client);
  });

  testWidgets('not on the list: offers the walk-in registration', (tester) async {
    final s = FakeFamilyServer((req) => req.url.path == '/distributions/5/find' ? json([]) : null);
    await http.runWithClient(() async {
      await pump(tester);
      await findByRef(tester);
      expect(find.textContaining('BEN-2026-000007 is not on this distribution\'s list'), findsOneWidget);
      expect(find.textContaining('register them as a walk-in family'), findsOneWidget);
    }, () => s.client);
  });

  testWidgets('a walk-in PIN is shown once, with a warning', (tester) async {
    tester.view.physicalSize = const Size(800, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.light(),
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () => showPinOnce(context, 'BEN-2026-000040', '048213'),
          child: const Text('open'),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.text('048213'), findsOneWidget);
    expect(find.text('Write it down for them now. It will not be shown again.'), findsOneWidget);
    await tester.tap(find.text('I gave the PIN'));
    await tester.pumpAndSettle();
    expect(find.text('048213'), findsNothing);
  });
}
