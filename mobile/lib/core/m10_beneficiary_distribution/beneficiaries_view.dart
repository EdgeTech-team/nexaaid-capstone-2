// Module 10: the Barangay Receiving Representative's Beneficiaries list
// (own barangay only, enforced by the backend), with the household actions:
// Verify (after two checks: ID seen, lives here), Reject (reason), Reopen,
// Merge duplicate (with why it looks like one), Not a duplicate, Add
// phone, and the ID photo. CSWS Main Office, the Administrator and the CSWS
// Disaster Unit open the same list read-only.
import 'dart:async';

import 'package:flutter/material.dart';

import '../m4_donation_management/paged_donation_entries.dart' show searchDebounce;
import '../shared/api.dart' show ApiResult, Roles;
import '../shared/paginated_list.dart';
import '../shared/widgets.dart';
import 'family_common.dart';

/// The status chips of the list (null = all).
const householdFilters = <(String, String?)>[
  ('All', null),
  ('Pending', 'Pending'),
  ('Verified', 'Verified'),
  ('Rejected', 'Rejected'),
  ('Possible duplicates', 'flagged'),
];

class BeneficiariesView extends StatefulWidget {
  /// Opened from the "new families registered" notification: that report,
  /// Pending only.
  final int? reportId;
  final String? initialFilter;

  const BeneficiariesView({super.key, this.reportId, this.initialFilter});

  @override
  State<BeneficiariesView> createState() => _BeneficiariesViewState();
}

class _BeneficiariesViewState extends State<BeneficiariesView> {
  late String? _filter = widget.initialFilter;
  late int? _reportId = widget.reportId;
  String _q = '';
  final _search = TextEditingController();
  Timer? _searchTimer;
  Map? _counts;
  // The rep's sitio filter: the sitios of its own barangay (/auth/me +
  // /lookups), the same dropdown as on the registration forms.
  List<Map> _sitios = const [];
  int? _sitioId;

  bool get canAct => api.role == Roles.barangay;

  late final c = PagedController(fetch: _fetch);

  Future<ApiResult> _fetch(int offset, int limit) => api.get(
    '/beneficiaries',
    query: {
      'limit': '$limit',
      'offset': '$offset',
      if (_reportId != null) 'report_id': '$_reportId',
      if (_sitioId != null) 'sitio_id': '$_sitioId',
      if (_filter == 'flagged') 'flagged': 'true',
      if (_filter != null && _filter != 'flagged') 'status': _filter!,
      if (_q.isNotEmpty) 'q': _q,
    },
  );

  @override
  void initState() {
    super.initState();
    _loadCounts();
    if (canAct) _loadSitios();
  }

  Future<void> _loadSitios() async {
    final rs = await Future.wait([api.get('/auth/me'), api.lookupsResult()]);
    if (!mounted || !rs[0].ok || !rs[1].ok) return;
    final own = (rs[0].json as Map)['assigned_barangay_id'];
    final all = (((rs[1].json as Map)['sitios'] as List?) ?? const []).cast<Map>();
    setState(() => _sitios = sitiosOf(all, own == null ? null : asInt(own)));
  }

  @override
  void dispose() {
    _searchTimer?.cancel();
    _search.dispose();
    c.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(BeneficiariesView old) {
    super.didUpdateWidget(old);
    if (old.reportId != widget.reportId || old.initialFilter != widget.initialFilter) {
      _reportId = widget.reportId;
      _filter = widget.initialFilter;
      _reload();
    }
  }

  Future<void> _loadCounts() async {
    final r = await api.get('/beneficiaries/counts',
        query: {if (_reportId != null) 'report_id': '$_reportId'});
    if (mounted && r.ok) setState(() => _counts = r.json as Map);
  }

  void _reload() {
    c.refresh(fetch: _fetch);
    _loadCounts();
  }

  Future<void> _open(Map h) async {
    final changed = await showHouseholdSheet(context, asInt(h['household_id']), canAct: canAct);
    if (changed == true) {
      c.reloadQuietly();
      _loadCounts();
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final counts = _counts;
    return PagedListView(
      controller: c,
      header: [
        if (counts != null)
          Padding(
            padding: const EdgeInsets.only(bottom: Space.sm),
            child: Wrap(
              spacing: Space.md,
              runSpacing: Space.xs,
              children: [
                Text('Registered ${counts['registered']}', style: t.titleSmall),
                Text('Verified ${counts['verified']}', style: t.titleSmall),
                if (_reportId != null)
                  Text('Affected families ${counts['affected_families'] ?? '—'}', style: t.titleSmall),
              ],
            ),
          ),
        if (counts != null && counts['over_affected'] == true)
          Padding(
            padding: const EdgeInsets.only(bottom: Space.sm),
            child: NoteBox.warning('${counts['registered']} families are registered but the report says '
                '${counts['affected_families']} were affected. Check for duplicates, or ask for the report '
                'to be updated.'),
          ),
        if (_reportId != null)
          Padding(
            padding: const EdgeInsets.only(bottom: Space.xs),
            child: InputChip(
              label: Text('Report #$_reportId'),
              onDeleted: () {
                setState(() => _reportId = null);
                _reload();
              },
            ),
          ),
        TextField(
          controller: _search,
          decoration: const InputDecoration(
            prefixIcon: Icon(Icons.search),
            hintText: 'Search name or BEN- number',
          ),
          onChanged: (v) {
            _searchTimer?.cancel();
            _searchTimer = Timer(searchDebounce, () {
              if (!mounted || v.trim() == _q) return;
              _q = v.trim();
              _reload();
            });
          },
        ),
        if (_sitios.isNotEmpty) ...[
          Gaps.v8,
          DropdownButtonFormField<int?>(
            key: const Key('beneficiaries-sitio'),
            initialValue: _sitioId,
            isExpanded: true,
            decoration: const InputDecoration(labelText: 'Sitio'),
            items: [
              const DropdownMenuItem<int?>(value: null, child: Text('All sitios')),
              for (final s in _sitios)
                DropdownMenuItem<int?>(value: asInt(s['id']), child: Text('${s['name']}')),
            ],
            onChanged: (v) {
              setState(() => _sitioId = v);
              _reload();
            },
          ),
        ],
        Gaps.v8,
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: [
              for (final (label, value) in householdFilters)
                Padding(
                  padding: const EdgeInsets.only(right: Space.xs),
                  child: ChoiceChip(
                    label: Text(label),
                    selected: _filter == value,
                    onSelected: (_) {
                      setState(() => _filter = value);
                      _reload();
                    },
                  ),
                ),
            ],
          ),
        ),
        Gaps.v8,
      ],
      itemBuilder: (context, h) => _HouseholdTile(h, onTap: () => _open(h)),
      empty: const EmptyView(
        icon: Icons.family_restroom,
        title: 'No families here yet',
        message: 'Families register on the NexaAid home page, or you add them at the distribution.',
      ),
      onRefresh: () async => _reload(),
    );
  }
}

class _HouseholdTile extends StatelessWidget {
  final Map h;
  final VoidCallback onTap;
  const _HouseholdTile(this.h, {required this.onTap});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return AppCard(
      onTap: onTap,
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(familyName(h), style: t.titleSmall),
                Text(
                  [
                    '${h['reference_no']}',
                    if (h['sitio_name'] != null) '${h['sitio_name']}',
                    '${h['member_count']} people',
                  ].join(' · '),
                  style: t.bodySmall,
                ),
                ExtraCareTag(h),
                if (h['flagged'] == true)
                  Text('Possible duplicate${h['duplicate_reason'] != null ? ': ${h['duplicate_reason']}' : ''}',
                      style: const TextStyle(color: warningColor)),
                if (h['registered_at_distribution'] == true)
                  Text('Walk-in', style: t.bodySmall),
              ],
            ),
          ),
          StatusChip('${h['status']}'),
        ],
      ),
    );
  }
}

/// One household with its actions. Returns true when something changed.
Future<bool?> showHouseholdSheet(BuildContext context, int id, {required bool canAct}) =>
    showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => HouseholdSheet(id: id, canAct: canAct),
    );

class HouseholdSheet extends StatefulWidget {
  final int id;
  final bool canAct;
  const HouseholdSheet({super.key, required this.id, required this.canAct});

  @override
  State<HouseholdSheet> createState() => _HouseholdSheetState();
}

class _HouseholdSheetState extends State<HouseholdSheet> {
  Map? _h;
  bool _changed = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final r = await api.get('/beneficiaries/${widget.id}');
    if (!mounted) return;
    setState(() {
      if (r.ok) {
        _h = r.json as Map;
      } else {
        _error = r.errorText;
      }
    });
  }

  Future<void> _do(String path, {Map<String, dynamic>? body, required String done}) async {
    final r = await act(context, () => api.post(path, body: body), success: done);
    if (!r.ok || !mounted) return;
    setState(() {
      _h = r.json as Map;
      _changed = true;
    });
  }

  Future<void> _reject() async {
    final v = await formDialog(context, title: 'Reject this family?', confirm: 'Reject', fields: const [
      DialogField('reason', 'Reason', hint: 'e.g. Not a resident of the barangay'),
    ]);
    if (v != null) await _do('/beneficiaries/${widget.id}/reject', body: {'reason': v['reason']}, done: 'Rejected');
  }

  Future<void> _merge(Map other) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Merge duplicate?'),
        content: Text('Keep ${other['reference_no']} (${familyName(other)}) and reject this one '
            'as its duplicate.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Merge')),
        ],
      ),
    );
    if (ok == true) {
      await _do('/beneficiaries/${widget.id}/merge',
          body: {'keep_household_id': other['household_id']}, done: 'Merged');
    }
  }

  Future<void> _addPhone() async {
    final phone = await askPhone(context);
    if (phone == null || !mounted) return;
    final r = await act(context, () => api.patch('/beneficiaries/${widget.id}/phone', body: {'phone': phone}),
        success: 'Phone number saved');
    if (r.ok && mounted) {
      setState(() {
        _h = r.json as Map;
        _changed = true;
      });
    }
  }

  Future<void> _showId() async {
    final (status, bytes) = await api.download('/beneficiaries/${widget.id}/id-photo');
    if (!mounted) return;
    if (bytes == null) {
      AppToast.error(context, status == 404 ? 'The ID photo is no longer kept.' : 'Could not open the ID photo.');
      return;
    }
    await showDialog<void>(
      context: context,
      builder: (ctx) => Dialog(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            InteractiveViewer(child: Image.memory(bytes)),
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final h = _h;
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) Navigator.of(context).pop(_changed);
      },
      child: Padding(
        padding: EdgeInsets.fromLTRB(Space.md, 0, Space.md, Space.lg + MediaQuery.viewInsetsOf(context).bottom),
        child: h == null
            ? (_error != null ? Text(_error!) : const Center(child: CircularProgressIndicator()))
            : SingleChildScrollView(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Row(
                      children: [
                        Expanded(child: Text(familyName(h), style: t.titleLarge)),
                        StatusChip('${h['status']}'),
                      ],
                    ),
                    Text('${h['reference_no']} · ${h['report_label'] ?? ''}', style: t.bodySmall),
                    Gaps.v8,
                    Text([
                      if (h['sitio_name'] != null) 'Sitio ${h['sitio_name']}',
                      '${h['member_count']} people',
                      h['phone'] ?? (h['has_lookup_pin'] == true ? 'No phone (has a PIN)' : 'No phone'),
                    ].join(' · ')),
                    ExtraCareTag(h),
                    for (final c in ((h['claimants'] as List?) ?? const []).cast<Map>())
                      Text('May claim: ${c['full_name']} (${c['relationship']})'),
                    if (h['anonymized'] == true) ...[
                      Gaps.v8,
                      const NoteBox('Personal details were removed after the keeping period (Data Privacy Act).'),
                    ],
                    if (h['rejection_reason'] != null) ...[
                      Gaps.v8,
                      NoteBox.danger('Rejected: ${h['rejection_reason']}'),
                    ],
                    if (h['flagged'] == true && h['possible_duplicate_of'] is Map) ...[
                      Gaps.v8,
                      NoteBox.warning(
                        'Possible duplicate of ${(h['possible_duplicate_of'] as Map)['reference_no']} '
                        '(${familyName(h['possible_duplicate_of'] as Map)})'
                        '${h['duplicate_reason'] != null ? '. Why: ${h['duplicate_reason']}' : ''}. '
                        'Resolve it before giving goods.',
                        action: widget.canAct
                            ? Wrap(
                                spacing: Space.xs,
                                children: [
                                  OutlinedButton(
                                    onPressed: () => _merge(h['possible_duplicate_of'] as Map),
                                    child: const Text('Merge (keep the other)'),
                                  ),
                                  OutlinedButton(
                                    onPressed: () => _do('/beneficiaries/${widget.id}/not-duplicate',
                                        done: 'Marked as not a duplicate'),
                                    child: const Text('Not a duplicate'),
                                  ),
                                ],
                              )
                            : null,
                      ),
                    ],
                    Gaps.v12,
                    if (h['has_id_photo'] == true)
                      OutlinedButton.icon(
                        onPressed: api.role == Roles.barangay || api.role == Roles.cswsMain ? _showId : null,
                        icon: const Icon(Icons.badge_outlined),
                        label: const Text('View ID photo'),
                      )
                    else
                      Text(h['id_photo_deleted'] == true
                          ? 'ID photo deleted after the retention period.'
                          : h['no_id_reason'] != null
                          ? 'No ID photo. Reason: ${h['no_id_reason']}'
                          : 'No ID photo.'),
                    if (h['has_id_number'] == true) Text('ID number on file', style: t.bodySmall),
                    if (widget.canAct) ...[
                      Gaps.v12,
                      if (h['status'] == 'Pending' && h['flagged'] != true)
                        AppButton('Verify', icon: Icons.verified, expand: true, onPressed: () async {
                          if (await askVerifyChecks(context) && mounted) {
                            await _do('/beneficiaries/${widget.id}/verify', body: verifyChecksBody(), done: 'Verified');
                          }
                        }),
                      if (h['status'] != 'Rejected') ...[
                        Gaps.v8,
                        AppButton('Reject', icon: Icons.block, expand: true,
                            variant: AppButtonVariant.secondary, onPressed: _reject),
                      ],
                      if (h['status'] == 'Rejected')
                        AppButton('Reopen', icon: Icons.undo, expand: true,
                            onPressed: () => _do('/beneficiaries/${widget.id}/reopen', done: 'Reopened')),
                      Gaps.v8,
                      AppButton(h['phone'] == null ? 'Add phone number' : 'Change phone number',
                          icon: Icons.phone, expand: true,
                          variant: AppButtonVariant.text, onPressed: _addPhone),
                    ],
                  ],
                ),
              ),
      ),
    );
  }
}
