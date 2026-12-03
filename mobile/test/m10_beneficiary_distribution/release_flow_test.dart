// Module 10: giving goods to a family, one screen per step.
//  - find by BEN- number -> check -> receiver -> items (family pack, live
//    balance) -> signature -> done with the release number
//  - already received goods today: "Give again" needs a reason (sent as
//    override_reason) and a photo of the receiver
//  - the server's 409 "already received" opens the same dialog
//  - every save carries a client_ref; a lost answer is saved again with the
//    same one
//  - the family's own pack (bigger for a big family) is filled in
//  - more than what is left cannot go on; Pending needs the two checks;
//    Rejected and possible duplicates are blocked
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/core/m10_beneficiary_distribution/family_scan.dart';
import 'package:mobile/core/m10_beneficiary_distribution/release_flow.dart';
import 'package:mobile/core/shared/api.dart';
import 'package:mobile/core/shared/design/design.dart';
import 'package:mobile/core/shared/upload_field.dart';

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

  /// Stands in for taking the receiver's photo (the camera is not in tests).
  Future<void> attachPhoto(WidgetTester tester) async {
    tester.widget<UploadField>(find.byKey(const Key('release-photo'))).onChanged(
        const UploadedFile(fileId: 'photo-1', url: '/uploads/photo-1', contentType: 'image/jpeg'));
    await tester.pump();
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
      expect(find.textContaining('Already received goods today: RL-2026-000021'), findsOneWidget);
      await next(tester);
      expect(find.text('This family already received goods today'), findsOneWidget);
      // No reason: it does not go on.
      await tester.tap(find.text('Give again'));
      await tester.pumpAndSettle();
      expect(find.text('Required'), findsOneWidget);
      await tester.enterText(find.byType(TextFormField).last, 'Family of 12');
      await tester.tap(find.text('Give again'));
      await tester.pumpAndSettle();
      await next(tester); // receiver
      await next(tester); // items
      // Giving again needs a photo of the person receiving.
      expect(find.text('Photo of the person receiving (needed)'), findsOneWidget);
      await signAndSave(tester);
      expect(find.text('Take a photo of the person receiving. It is needed when giving again.'), findsOneWidget);
      expect(s.to('/distributions/5/releases'), isEmpty);
      await attachPhoto(tester);
      await signAndSave(tester);
      final body = s.body('/distributions/5/releases');
      expect(body['override_reason'], 'Family of 12');
      expect(body['photo_file_id'], 'photo-1');
      expect(find.text('Goods given'), findsOneWidget);
    }, () => s.client);
  });

  testWidgets('the server\'s 409 opens the same "Give again" dialog and resends', (tester) async {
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
      await attachPhoto(tester);
      await signAndSave(tester);
      expect(find.text('This family already received goods today'), findsOneWidget);
      await tester.enterText(find.byType(TextFormField).last, 'Second round');
      await tester.runAsync(() async {
        await tester.tap(find.text('Give again'));
        await Future<void>.delayed(const Duration(milliseconds: 300));
      });
      await tester.pumpAndSettle();
      final sent = s.to('/distributions/5/releases').toList();
      expect(sent, hasLength(2));
      expect(jsonDecode(sent.last.body)['override_reason'], 'Second round');
      // Nothing was saved the first time: the same client_ref goes again.
      expect(jsonDecode(sent.last.body)['client_ref'], jsonDecode(sent.first.body)['client_ref']);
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

  testWidgets('Pending needs both checks; they go out with verify_now', (tester) async {
    final s = server(() => found(status: 'Pending', block: 'Pending'));
    await http.runWithClient(() async {
      await pump(tester);
      await findByRef(tester);
      expect(find.text('Not checked yet. Check both, then you can give the goods.'), findsOneWidget);
      expect(tester.widget<AppButton>(find.widgetWithText(AppButton, 'Next')).onPressed, isNull);
      await tester.tap(find.byKey(const Key('verify-identity')));
      await tester.pump();
      // One check is not enough.
      expect(tester.widget<AppButton>(find.widgetWithText(AppButton, 'Next')).onPressed, isNull);
      await tester.tap(find.byKey(const Key('verify-lives-here')));
      await tester.pump();
      await next(tester);
      await next(tester);
      await next(tester);
      await signAndSave(tester);
      final body = s.body('/distributions/5/releases');
      expect((body['verify_now'], body['identity_checked'], body['lives_in_area']), (true, true, true));
    }, () => s.client);
  });

  testWidgets('someone else receiving needs a photo', (tester) async {
    final s = server(() => found());
    await http.runWithClient(() async {
      await pump(tester);
      await findByRef(tester);
      await next(tester);
      await tester.tap(find.text('Someone else'));
      await tester.pump();
      await tester.enterText(find.widgetWithText(TextFormField, 'Their full name'), 'Rosa Cruz');
      await tester.enterText(find.widgetWithText(TextFormField, 'Relationship to the family head'), 'Neighbor');
      await tester.pump();
      await next(tester);
      await next(tester);
      expect(find.text('Photo of the person receiving (needed)'), findsOneWidget);
      await signAndSave(tester);
      expect(s.to('/distributions/5/releases'), isEmpty);
      await attachPhoto(tester);
      await signAndSave(tester);
      expect(s.body('/distributions/5/releases')['photo_file_id'], 'photo-1');
    }, () => s.client);
  });

  testWidgets('a lost answer: saving again sends the same client_ref', (tester) async {
    var calls = 0;
    final s = server(() => found(), release: (req) {
      calls++;
      return calls == 1 ? throw http.ClientException('offline') : json(releaseOut(), 200);
    });
    await http.runWithClient(() async {
      await pump(tester);
      await findByRef(tester);
      await next(tester);
      await next(tester);
      await next(tester);
      await signAndSave(tester);
      expect(find.textContaining('It will not be recorded twice.'), findsOneWidget);
      await signAndSave(tester);
      final sent = s.to('/distributions/5/releases').toList();
      expect(sent, hasLength(2));
      final first = jsonDecode(sent.first.body)['client_ref'] as String;
      expect(first, matches(RegExp(r'^[a-f0-9]{32}$')));
      expect(jsonDecode(sent.last.body)['client_ref'], first);
      expect(find.text('Goods given'), findsOneWidget);
    }, () => s.client);
  });

  testWidgets('a big family gets the bigger pack the server worked out', (tester) async {
    final s = server(() => {
          ...found(),
          'member_count': 9,
          'senior_count': 2,
          'needs_extra_care': true,
          'pack': [
            {'item_id': 1, 'quantity': 10},
            {'item_id': 2, 'quantity': 8},
          ],
        });
    await http.runWithClient(() async {
      await pump(tester, dist: {...distribution(), 'large_family_from': 8});
      await findByRef(tester);
      expect(find.text('Extra care: 2 seniors'), findsOneWidget);
      expect(find.text('Big family: the bigger pack is filled in.'), findsOneWidget);
      await next(tester);
      await next(tester);
      expect(tester.widget<TextField>(find.byKey(const Key('qty-1'))).controller!.text, '10');
      expect(tester.widget<TextField>(find.byKey(const Key('qty-2'))).controller!.text, '8');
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
