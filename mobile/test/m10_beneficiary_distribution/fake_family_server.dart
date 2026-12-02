// Module 10 widget tests: a small fake of the beneficiary endpoints, with
// the same response shapes as backend/app/core/m10_beneficiary_distribution.
import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

/// A 1x1 transparent PNG (base64), standing in for the QR images.
const tinyPng =
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';

const household = {
  'household_id': 7,
  'reference_no': 'BEN-2026-000007',
  'report_id': 3,
  'report_label': '#3 Flood - Barangay Test',
  'barangay_id': 1,
  'barangay_name': 'Barangay Test',
  'sitio_id': 1,
  'sitio_name': 'Sitio Test',
  'first_name': 'Lorna',
  'family_name': 'Tan',
  'phone': '09171234567',
  'has_lookup_pin': false,
  'member_count': 5,
  'status': 'Verified',
  'rejection_reason': null,
  'flagged': false,
  'possible_duplicate_of': null,
  'duplicate_of': null,
  'registered_at_distribution': false,
  'has_id_photo': true,
  'id_photo_deleted': false,
  'claimants': [
    {'claimant_id': 4, 'full_name': 'Pedro Tan', 'relationship': 'Son'},
  ],
  'verified_at': '2026-12-01T02:00:00Z',
  'created_at': '2026-12-01T01:00:00Z',
};

Map<String, dynamic> distribution({String status = 'Ongoing', int riceLeft = 20}) => {
  'distribution_id': 5,
  'delivery_id': 11,
  'report_id': 3,
  'report_label': '#3 Flood - Barangay Test',
  'barangay_id': 1,
  'barangay_name': 'Barangay Test',
  'status': status,
  'started_at': '2026-12-02T01:00:00Z',
  'stock': [
    {'item_id': 1, 'item_name': 'Rice', 'unit': 'kg', 'received': 30, 'released': 30 - riceLeft,
     'returned': 0, 'balance': riceLeft},
    {'item_id': 2, 'item_name': 'Canned Goods', 'unit': 'cans', 'received': 40, 'released': 0,
     'returned': 0, 'balance': 40},
  ],
  'pack': [
    {'item_id': 1, 'item_name': 'Rice', 'unit': 'kg', 'quantity': 5},
    {'item_id': 2, 'item_name': 'Canned Goods', 'unit': 'cans', 'quantity': 4},
  ],
  'families_covered_estimate': riceLeft ~/ 5,
  'families_served': 2,
  'registered': 12,
  'verified': 9,
  'affected_families': 40,
};

const alreadyReceived = {
  'release_id': 21,
  'release_no': 'RL-2026-000021',
  'released_at': '2026-12-02T02:00:00Z',
  'receiver_name': 'Lorna Tan',
  'released_by': 'Ana Reyes',
};

Map<String, dynamic> releaseOut({bool override = false, String? reason}) => {
  'release_id': 22,
  'release_no': 'RL-2026-000022',
  'distribution_id': 5,
  'household_id': 7,
  'household_reference_no': 'BEN-2026-000007',
  'receiver_type': 'Head',
  'claimant_id': null,
  'receiver_name': 'Lorna Tan',
  'receiver_relationship': null,
  'items': [
    {'item_id': 1, 'item_name': 'Rice', 'unit': 'kg', 'quantity': 5},
    {'item_id': 2, 'item_name': 'Canned Goods', 'unit': 'cans', 'quantity': 4},
  ],
  'has_photo': false,
  'is_override': override,
  'override_reason': reason,
  'released_at': '2026-12-02T03:00:00Z',
  'released_by': 'Ana Reyes',
  'voided_at': null,
  'voided_by': null,
  'void_reason': null,
};

Map<String, dynamic> statusOut({String status = 'Verified', bool withRelease = true}) => {
  'reference_no': 'BEN-2026-000007',
  'qr_image_base64': tinyPng,
  'status': status,
  'rejection_reason': status == 'Rejected' ? 'Not a resident of the barangay' : null,
  'registered_at': '2026-12-01T01:00:00Z',
  'report_label': '#3 Flood - Barangay Test',
  'barangay_name': 'Barangay Test',
  'releases': [
    if (withRelease)
      {
        'release_no': 'RL-2026-000022',
        'released_at': '2026-12-02T03:00:00Z',
        'items': [
          {'item_name': 'Rice', 'unit': 'kg', 'quantity': 5},
        ],
        'receiver_name': 'Lorna Tan',
        'recorded_by': 'Ana Reyes',
      },
  ],
  'complaints': <Map>[],
};

/// Records every request; [handler] answers (null = 404).
class FakeFamilyServer {
  final requests = <http.Request>[];
  final http.Response? Function(http.Request req) handler;

  FakeFamilyServer(this.handler);

  MockClient get client => MockClient((req) async {
    requests.add(req);
    return handler(req) ?? http.Response('{"detail":"Not found"}', 404);
  });

  Iterable<http.Request> to(String path, [String method = 'POST']) =>
      requests.where((r) => r.url.path == path && r.method == method);

  Map body(String path) => jsonDecode(to(path).last.body) as Map;
}

http.Response json(Object body, [int status = 200, Map<String, String> headers = const {}]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json', ...headers});
