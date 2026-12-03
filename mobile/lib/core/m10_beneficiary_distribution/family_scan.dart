// Module 10: scanning a family's relief QR, the same way CSWS Main Office
// scans a donation QR (Receive tab): one big "Scan family QR" button, the
// shared camera ScannerPage (with "Scan from a photo"), and the family opens
// right away.
//
// The family QR holds only its reference number (BEN-2026-000231). A donation
// QR (DON-...) or any other code is refused here, before asking the server,
// with a message that says what was scanned.
import 'package:flutter/material.dart';

import '../m5_inventory/csws_screens.dart' show ScannerPage;
import '../shared/widgets.dart';
import 'beneficiaries_view.dart' show showHouseholdSheet;
import 'family_common.dart';
import 'release_flow.dart';

final _refRe = RegExp(r'BEN-\d{4}-\d{6,}');

/// The family reference in a scanned or typed text ('ben-2026-000231 ' ->
/// 'BEN-2026-000231'), or null when it is not a family QR.
String? familyReference(String? raw) =>
    _refRe.firstMatch((raw ?? '').trim().toUpperCase())?.group(0);

/// What to tell the rep when [raw] is not a family QR.
String notAFamilyQr(String raw) => raw.trim().toUpperCase().startsWith('DON-')
    ? 'That is a donation QR. Scan the family\'s relief QR (it starts with BEN-).'
    : 'That is not a NexaAid family QR. Its reference starts with BEN-.';

Future<String?> _camera(BuildContext context) => Navigator.of(context).push<String>(
  MaterialPageRoute(
    builder: (_) => const ScannerPage(
      title: 'Scan family QR',
      prompt: 'Point the camera at the family\'s QR code',
    ),
  ),
);

/// Opens the camera and returns the scanned text (null = closed). Widget
/// tests replace it (there is no camera there), then call
/// [resetFamilyScanner].
Future<String?> Function(BuildContext context) scanFamilyQr = _camera;

/// Restores the camera after a test replaced [scanFamilyQr].
@visibleForTesting
void resetFamilyScanner() => scanFamilyQr = _camera;

void _say(BuildContext context, String text) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(backgroundColor: AppColors.danger, content: Text(text)));
}

/// Families tab: scan, then open the family where the rep can act on it.
///  - an Ongoing distribution for the family's report: straight into giving
///    goods, at the Check step (several: the rep picks the delivery)
///  - none: the household (verify, reject, add phone ...)
Future<void> scanAndOpenFamily(BuildContext context) async {
  final raw = await scanFamilyQr(context);
  if (raw == null || !context.mounted) return;
  await openFamilyByQr(context, raw);
}

Future<void> openFamilyByQr(BuildContext context, String raw) async {
  final ref = familyReference(raw);
  if (ref == null) return _say(context, notAFamilyQr(raw));
  final r = await api.get('/beneficiaries', query: {'q': ref, 'limit': '1', 'offset': '0'});
  if (!context.mounted) return;
  if (!r.ok) return _say(context, r.status == 0 ? 'Cannot reach the server' : r.errorText);
  final rows = (r.json as List).cast<Map>();
  final h = rows.where((x) => x['reference_no'] == ref).firstOrNull;
  if (h == null) return _say(context, 'No family with $ref is registered in your barangay.');

  final open = await api.get('/distributions', query: {
    'report_id': '${h['report_id']}',
    'status': 'Ongoing',
  });
  if (!context.mounted) return;
  final dists = open.ok ? (open.json as List).cast<Map>() : const <Map>[];
  if (dists.isEmpty) {
    await showHouseholdSheet(context, asInt(h['household_id']), canAct: true);
    return;
  }
  final dist = dists.length == 1 ? dists.first : await _pickDistribution(context, dists);
  if (dist == null || !context.mounted) return;
  final found = await api.get('/distributions/${dist['distribution_id']}/find', query: {'ref': ref});
  if (!context.mounted) return;
  final row = found.ok && (found.json as List).isNotEmpty ? (found.json as List).first as Map : null;
  if (row == null) return _say(context, 'No family with $ref is on this distribution\'s list.');
  await openReleaseFlow(context, dist, household: row);
}

Future<Map?> _pickDistribution(BuildContext context, List<Map> dists) => showModalBottomSheet<Map>(
  context: context,
  showDragHandle: true,
  builder: (ctx) => SafeArea(
    child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        const Padding(
          padding: EdgeInsets.all(Space.md),
          child: Text('Which delivery are you giving out?'),
        ),
        for (final d in dists)
          ListTile(
            title: Text('Delivery #${d['delivery_id']} · ${d['report_label'] ?? ''}'),
            subtitle: Text('${d['families_served']} families served so far'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => Navigator.pop(ctx, d),
          ),
      ],
    ),
  ),
);

/// The big button at the top of a tab, like CSWS Receive's "Scan QR code".
class ScanFamilyButton extends StatelessWidget {
  final VoidCallback onPressed;
  const ScanFamilyButton({super.key, required this.onPressed});

  @override
  Widget build(BuildContext context) => FilledButton.icon(
    key: const Key('scan-family-qr'),
    onPressed: onPressed,
    style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(52)),
    icon: const Icon(Icons.qr_code_scanner),
    label: const Text('Scan family QR'),
  );
}
