// Module 10 safeguards on the staff and public forms:
//  - walk-in: a photo of the ID or the reason there is none; both checks;
//    the extra-care counts; one client_ref kept when saving again
//  - extra-care counts can never be more than the people in the family
//  - the family pack can have a bigger pack for big families
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/core/m10_beneficiary_distribution/distribute_screens.dart';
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
  });

  Future<void> pump(WidgetTester tester, Widget home) async {
    tester.view.physicalSize = const Size(800, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(theme: AppTheme.light(), home: home));
    await tester.pumpAndSettle();
  }

  Future<void> tap(WidgetTester tester, Finder f) async {
    await tester.ensureVisible(f);
    await tester.tap(f);
    await tester.pumpAndSettle();
  }

  group('walk-in', () {
    var calls = 0;
    FakeFamilyServer server() => FakeFamilyServer((req) => switch (req.url.path) {
          '/lookups' => json({'barangays': [], 'sitios': []}),
          '/distributions/5/walk-in' => (++calls == 1)
              ? throw http.ClientException('offline')
              : json({
                  'household': {...household, 'status': 'Pending', 'phone': '09171234567'},
                  'lookup_pin': null,
                  'message': 'Looks like a family already registered. Check it in Beneficiaries.',
                }, 201),
          _ => null,
        });

    testWidgets('needs an ID photo or a reason, both checks; resends the same client_ref', (tester) async {
      calls = 0;
      final s = server();
      await http.runWithClient(() async {
        await pump(tester, Navigator(onGenerateRoute: (_) => MaterialPageRoute(
            builder: (_) => WalkInScreen(distribution: distribution()))));
        await tester.enterText(find.widgetWithText(TextFormField, 'First name'), 'Rosa');
        await tester.enterText(find.widgetWithText(TextFormField, 'Family name'), 'Cruz');
        await tester.enterText(find.byKey(const Key('walk-in-members')), '4');
        await tester.enterText(find.byKey(const Key('care-seniors')), '5');
        await tester.tap(find.text('I read this to the family and they agree.'));
        await tester.pump();

        // No ID photo and no reason; more seniors than people.
        await tap(tester, find.text('Register and continue'));
        expect(find.text('Take a photo of their ID, or write why there is none'), findsOneWidget);
        expect(find.text('More than the 4 people in the family'), findsOneWidget);
        expect(s.to('/distributions/5/walk-in'), isEmpty);

        await tester.enterText(find.byKey(const Key('walk-in-no-id-reason')), 'ID lost in the flood');
        await tester.enterText(find.byKey(const Key('care-seniors')), '1');
        await tester.enterText(find.byKey(const Key('walk-in-id-number')), '12');
        await tap(tester, find.text('Register and continue'));
        expect(find.text('Type the number as printed on the card, or leave it empty'), findsOneWidget);
        await tester.enterText(find.byKey(const Key('walk-in-id-number')), '');

        // The two checks.
        await tap(tester, find.text('Register and continue'));
        expect(find.text('Tick both checks before registering the family.'), findsOneWidget);
        expect(s.to('/distributions/5/walk-in'), isEmpty);
        await tap(tester, find.byKey(const Key('verify-identity')));
        await tap(tester, find.byKey(const Key('verify-lives-here')));

        // The answer is lost: saving again sends the same client_ref.
        await tap(tester, find.text('Register and continue'));
        expect(find.textContaining('will not be registered twice'), findsOneWidget);
        await tap(tester, find.text('Register and continue'));
        final sent = s.to('/distributions/5/walk-in').toList();
        expect(sent, hasLength(2));
        final first = jsonDecode(sent.first.body) as Map;
        final last = jsonDecode(sent.last.body) as Map;
        expect(last['client_ref'], first['client_ref']);
        expect(last, containsPair('no_id_reason', 'ID lost in the flood'));
        expect(last.containsKey('id_photo'), isFalse);
        expect(last.containsKey('id_number'), isFalse);
        expect((last['identity_checked'], last['lives_in_area']), (true, true));
        expect((last['member_count'], last['senior_count'], last['pwd_count']), (4, 1, 0));
        await tester.pump(const Duration(seconds: 6));
        await tester.pumpAndSettle();
      }, () => s.client);
    });
  });

  testWidgets('the pack dialog: a bigger pack for families of N or more', (tester) async {
    Map<String, dynamic>? saved;
    await pump(tester, Builder(builder: (context) => Scaffold(
      body: TextButton(
        onPressed: () async {
          saved = await showDialog<Map<String, dynamic>>(
            context: context,
            builder: (_) => PackDialog(
              stock: (distribution()['stock'] as List).cast<Map>(),
              pack: (distribution()['pack'] as List).cast<Map>(),
            ),
          );
        },
        child: const Text('open'),
      ),
    )));
    await tap(tester, find.text('open'));
    expect(find.byKey(const Key('pack-big-from')), findsNothing);
    await tap(tester, find.byKey(const Key('pack-big')));
    // On, but no size: it says so.
    await tap(tester, find.text('Save'));
    expect(find.text('Families of how many people? Type 2 to 50.'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('pack-big-from')), '8');
    await tester.enterText(find.byKey(const Key('pack-big-1')), '10');
    await tap(tester, find.text('Save'));
    expect(saved, {
      'items': [
        {'item_id': 1, 'quantity': 5, 'large_quantity': 10},
        {'item_id': 2, 'quantity': 4},
      ],
      'large_family_from': 8,
    });
  });
}
