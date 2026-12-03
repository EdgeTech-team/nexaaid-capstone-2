// Module 10: the Barangay Receiving Representative's Distribute view.
//
//   DistributeView        this barangay's distributions + "Start" on a
//                         delivery the barangay confirmed receiving
//   DistributionScreen    stock (received / given / returned / left),
//                         families served, the family pack and its estimate,
//                         Give goods, Walk-in, Releases (a release can be
//                         cancelled the same day), Distribution report
//
// One distribution per delivery; stock is what the barangay counted on the
// receipt. Releases, cancelling, the pack and walk-ins only while Ongoing (the
// backend refuses them otherwise; the buttons are hidden here too).
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../shared/api.dart' show ApiResult, Roles;
import '../shared/paginated_list.dart';
import '../shared/widgets.dart';
import 'distribution_report_screen.dart';
import 'family_common.dart';
import 'release_flow.dart';

class DistributeView extends StatefulWidget {
  const DistributeView({super.key});

  @override
  State<DistributeView> createState() => _DistributeViewState();
}

class _DistributeViewState extends State<DistributeView> {
  late final c = PagedController(
    fetch: (offset, limit) =>
        api.get('/distributions', query: {'limit': '$limit', 'offset': '$offset'}),
  );

  @override
  void dispose() {
    c.dispose();
    super.dispose();
  }

  Future<void> _start() async {
    final picked = await showModalBottomSheet<int>(
      context: context,
      showDragHandle: true,
      isScrollControlled: true,
      builder: (_) => const _PickDelivery(),
    );
    if (picked == null || !mounted) return;
    final r = await act(context, () => api.post('/distributions', body: {'delivery_id': picked}),
        success: 'Distribution started');
    if (!r.ok || !mounted) return;
    await c.reloadQuietly();
    if (mounted) await openDistribution(context, asInt((r.json as Map)['distribution_id']));
    c.reloadQuietly();
  }

  @override
  Widget build(BuildContext context) {
    final canStart = api.role == Roles.barangay;
    return PagedListView(
      controller: c,
      header: [
        if (canStart)
          AppButton('Start a distribution', icon: Icons.play_arrow, expand: true, onPressed: _start),
        Gaps.v12,
      ],
      itemBuilder: (context, d) => DistributionTile(d, onTap: () async {
        await openDistribution(context, asInt(d['distribution_id']));
        c.reloadQuietly();
      }),
      empty: const EmptyView(
        icon: Icons.inventory_outlined,
        title: 'No distributions yet',
        message: 'Start one after you confirm receiving a delivery.',
      ),
      onRefresh: () => c.reloadQuietly(),
    );
  }
}

class DistributionTile extends StatelessWidget {
  final Map d;
  final VoidCallback onTap;
  const DistributionTile(this.d, {super.key, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return AppCard(
      onTap: onTap,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text('Distribution #${d['distribution_id']} · Delivery #${d['delivery_id']}',
                    style: t.titleSmall),
              ),
              StatusChip('${d['status']}'),
            ],
          ),
          Text('${d['report_label'] ?? ''}', style: t.bodySmall),
          Gaps.v8,
          FamiliesServedBar(
            served: asInt(d['families_served']),
            affected: d['affected_families'] == null ? null : asInt(d['affected_families']),
          ),
        ],
      ),
    );
  }
}

/// Confirmed deliveries of this barangay that have no distribution yet.
class _PickDelivery extends StatelessWidget {
  const _PickDelivery();

  @override
  Widget build(BuildContext context) {
    return Loader(
      load: [
        () => api.get('/deliveries/', query: {'status': 'Confirmed'}),
        () => api.get('/distributions'),
      ],
      builder: (context, d) {
        final used = {for (final x in (d[1] as List).cast<Map>()) asInt(x['delivery_id'])};
        final rows = (d[0] as List).cast<Map>().where((x) => !used.contains(asInt(x['delivery_id']))).toList();
        return Padding(
          padding: Space.page,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text('Which delivery are you giving out?', style: Theme.of(context).textTheme.titleMedium),
              Gaps.v8,
              if (rows.isEmpty)
                const Text('No received delivery is waiting. Confirm a delivery in Incoming aid first.'),
              for (final x in rows)
                ListTile(
                  title: Text('Delivery #${x['delivery_id']} · ${x['report_label'] ?? ''}'),
                  subtitle: Text([
                    for (final i in ((x['items'] as List?) ?? const []).cast<Map>())
                      '${i['received_quantity'] ?? i['quantity']} ${i['unit'] ?? ''} ${i['item_name'] ?? ''}'.trim(),
                  ].join(', ')),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () => Navigator.pop(context, asInt(x['delivery_id'])),
                ),
            ],
          ),
        );
      },
    );
  }
}

Future<void> openDistribution(BuildContext context, int id) => Navigator.of(context)
    .push(MaterialPageRoute(builder: (_) => DistributionScreen(id: id)));

class DistributionScreen extends StatefulWidget {
  final int id;
  const DistributionScreen({super.key, required this.id});

  @override
  State<DistributionScreen> createState() => _DistributionScreenState();
}

class _DistributionScreenState extends State<DistributionScreen> {
  Map? _d;
  List<Map> _releases = const [];
  String? _error;

  bool get _rep => api.role == Roles.barangay;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final rs = await Future.wait([
      api.get('/distributions/${widget.id}'),
      api.get('/distributions/${widget.id}/releases'),
    ]);
    if (!mounted) return;
    setState(() {
      if (rs[0].ok) {
        _d = rs[0].json as Map;
        _releases = rs[1].ok ? (rs[1].json as List).cast<Map>() : const [];
        _error = null;
      } else {
        _error = rs[0].errorText;
      }
    });
  }

  Future<void> _editPack() async {
    final d = _d!;
    final stock = (d['stock'] as List).cast<Map>();
    final saved = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (_) => PackDialog(
        stock: stock,
        pack: (d['pack'] as List).cast<Map>(),
        largeFamilyFrom: d['large_family_from'] == null ? null : asInt(d['large_family_from']),
      ),
    );
    if (saved == null || !mounted) return;
    final r = await act(context, () => api.put('/distributions/${widget.id}/pack', body: saved),
        success: 'Family pack saved');
    if (r.ok) _load();
  }

  /// "Cancel this release" (the server's void): only on the same day; the
  /// goods go back to what is left. The family gets a text if it has a phone.
  Future<void> _cancelRelease(Map rel) async {
    final v = await formDialog(context,
        title: 'Cancel release ${rel['release_no']}?',
        message: 'Use this only for a mistake, on the same day. The goods count as not given, '
            'and go back to what is left.',
        confirm: 'Cancel this release',
        dismiss: 'Keep it',
        fields: const [DialogField('reason', 'Why cancel it?', hint: 'e.g. Recorded for the wrong family')]);
    if (v == null || !mounted) return;
    final r = await act(context, () => api.post('/releases/${rel['release_id']}/void', body: {'reason': v['reason']}),
        success: 'Release cancelled');
    if (r.ok) _load();
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final d = _d;
    return Scaffold(
      appBar: AppBar(title: Text('Distribution #${widget.id}')),
      body: d == null
          ? Center(child: _error != null ? Text(_error!) : const CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: Space.page,
                children: [
                  Row(
                    children: [
                      Expanded(child: Text('${d['report_label'] ?? ''}', style: t.titleMedium)),
                      StatusChip('${d['status']}'),
                    ],
                  ),
                  Text('Delivery #${d['delivery_id']} · ${d['barangay_name'] ?? ''}', style: t.bodySmall),
                  Gaps.v12,
                  FamiliesServedBar(
                    served: asInt(d['families_served']),
                    affected: d['affected_families'] == null ? null : asInt(d['affected_families']),
                  ),
                  Text('Registered ${d['registered']} · Verified ${d['verified']}', style: t.bodySmall),
                  if (d['status'] == 'Needs clarification')
                    const Padding(
                      padding: EdgeInsets.only(top: Space.sm),
                      child: NoteBox.warning('CSWS asked a question about the report. Open the report to answer.'),
                    ),
                  Gaps.v16,
                  Text('Stock', style: t.titleMedium),
                  Gaps.v4,
                  StockTable(stock: (d['stock'] as List).cast<Map>()),
                  Gaps.v16,
                  Row(
                    children: [
                      Expanded(child: Text('Family pack', style: t.titleMedium)),
                      if (_rep && d['status'] == 'Ongoing')
                        TextButton.icon(onPressed: _editPack, icon: const Icon(Icons.edit), label: const Text('Edit')),
                    ],
                  ),
                  if ((d['pack'] as List).isEmpty)
                    const Text('Not set yet. Set what each family gets.')
                  else ...[
                    for (final p in (d['pack'] as List).cast<Map>()) Text('• ${itemLine(p)}'),
                    if (d['large_family_from'] != null) ...[
                      Gaps.v4,
                      Text('Families of ${d['large_family_from']} or more get: ${[
                        for (final p in (d['pack'] as List).cast<Map>())
                          itemLine({...p, 'quantity': p['large_quantity'] ?? p['quantity']}),
                      ].join(', ')}'),
                    ],
                    Gaps.v4,
                    Text('Enough for about ${d['families_covered_estimate']} more families.',
                        style: t.bodyMedium?.copyWith(fontWeight: FontWeight.w600)),
                  ],
                  Gaps.v16,
                  if (_rep && d['status'] == 'Ongoing') ...[
                    // Like CSWS Receive: scan first, the family opens at once.
                    AppButton('Scan family QR', icon: Icons.qr_code_scanner, expand: true, large: true,
                        onPressed: () async {
                      await openReleaseFlow(context, d, scan: true);
                      _load();
                    }),
                    Gaps.v8,
                    AppButton('Find a family by name or number', icon: Icons.search, expand: true,
                        variant: AppButtonVariant.secondary, onPressed: () async {
                      await openReleaseFlow(context, d);
                      _load();
                    }),
                    Gaps.v8,
                    AppButton('Register a walk-in family', icon: Icons.person_add_alt_1, expand: true,
                        variant: AppButtonVariant.secondary, onPressed: () async {
                      await openWalkIn(context, d);
                      _load();
                    }),
                    Gaps.v8,
                  ],
                  AppButton('Distribution report', icon: Icons.summarize_outlined, expand: true,
                      variant: AppButtonVariant.secondary, onPressed: () async {
                    await openDistributionReport(context, widget.id);
                    _load();
                  }),
                  Gaps.v24,
                  Text('Goods given out (${_releases.length})', style: t.titleMedium),
                  for (final r in _releases)
                    ReleaseTile(r,
                        onCancel: _rep && d['status'] == 'Ongoing' && r['voided_at'] == null && _today(r['released_at'])
                            ? () => _cancelRelease(r)
                            : null),
                  Gaps.v32,
                ],
              ),
            ),
    );
  }

  /// Released today in the Philippines (UTC+8): it can still be cancelled.
  static bool _today(Object? iso) {
    final at = DateTime.tryParse('$iso');
    if (at == null) return false;
    final ph = at.toUtc().add(const Duration(hours: 8));
    final now = DateTime.now().toUtc().add(const Duration(hours: 8));
    return ph.year == now.year && ph.month == now.month && ph.day == now.day;
  }
}

/// Received / given / returned / left per item.
class StockTable extends StatelessWidget {
  final List<Map> stock;
  const StockTable({super.key, required this.stock});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Table(
      columnWidths: const {0: FlexColumnWidth(3)},
      children: [
        TableRow(children: [
          for (final h in ['Item', 'Received', 'Given', 'Left']) Text(h, style: t.labelMedium),
        ]),
        for (final s in stock)
          TableRow(children: [
            Text('${s['item_name']} (${s['unit'] ?? ''})'),
            Text('${s['received']}'),
            Text('${s['released']}'),
            Text('${s['balance']}', style: const TextStyle(fontWeight: FontWeight.w700)),
          ]),
      ],
    );
  }
}

class ReleaseTile extends StatelessWidget {
  final Map r;
  final VoidCallback? onCancel;
  const ReleaseTile(this.r, {super.key, this.onCancel});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cancelled = r['voided_at'] != null;
    return AppCard(
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('${r['release_no']} · ${r['household_reference_no'] ?? ''}',
                    style: t.titleSmall?.copyWith(decoration: cancelled ? TextDecoration.lineThrough : null)),
                Text([for (final i in ((r['items'] as List?) ?? const []).cast<Map>()) itemLine(i)].join(', ')),
                Text('To ${r['receiver_name']}', style: t.bodySmall),
                if (r['is_override'] == true)
                  Text('Given again: ${r['override_reason']}', style: const TextStyle(color: warningColor)),
                if (cancelled) Text('Cancelled: ${r['void_reason']}', style: const TextStyle(color: AppColors.danger)),
              ],
            ),
          ),
          if (onCancel != null) TextButton(onPressed: onCancel, child: const Text('Cancel this release')),
        ],
      ),
    );
  }
}

/// The family pack, with an optional bigger pack for big families. Returns
/// the PUT /distributions/{id}/pack body, or null when cancelled.
class PackDialog extends StatefulWidget {
  final List<Map> stock;
  final List<Map> pack;
  final int? largeFamilyFrom;
  const PackDialog({super.key, required this.stock, required this.pack, this.largeFamilyFrom});

  @override
  State<PackDialog> createState() => _PackDialogState();
}

class _PackDialogState extends State<PackDialog> {
  late final _byItem = {for (final p in widget.pack) asInt(p['item_id']): p};
  late final _qty = {
    for (final s in widget.stock)
      asInt(s['item_id']): TextEditingController(text: _byItem[asInt(s['item_id'])]?['quantity']?.toString() ?? ''),
  };
  late final _large = {
    for (final s in widget.stock)
      asInt(s['item_id']):
          TextEditingController(text: _byItem[asInt(s['item_id'])]?['large_quantity']?.toString() ?? ''),
  };
  late bool _big = widget.largeFamilyFrom != null;
  late final _from = TextEditingController(text: widget.largeFamilyFrom?.toString() ?? '');
  String? _error;

  void _save() {
    final from = int.tryParse(_from.text.trim());
    if (_big && (from == null || from < 2 || from > maxFamilyMembers)) {
      setState(() => _error = 'Families of how many people? Type 2 to $maxFamilyMembers.');
      return;
    }
    final items = [
      for (final e in _qty.entries)
        if ((int.tryParse(e.value.text) ?? 0) > 0)
          {
            'item_id': e.key,
            'quantity': int.parse(e.value.text),
            if (_big && (int.tryParse(_large[e.key]!.text) ?? 0) > 0) 'large_quantity': int.parse(_large[e.key]!.text),
          },
    ];
    if (items.isEmpty) {
      setState(() => _error = 'Put at least one item in the pack.');
      return;
    }
    Navigator.pop(context, {'items': items, 'large_family_from': _big ? from : null});
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Family pack'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text('What does each family get? Leave empty for items not in the pack.'),
            Gaps.v8,
            for (final s in widget.stock)
              Padding(
                padding: const EdgeInsets.only(bottom: Space.xs),
                child: TextField(
                  key: Key('pack-${s['item_id']}'),
                  controller: _qty[asInt(s['item_id'])],
                  keyboardType: TextInputType.number,
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  decoration: InputDecoration(
                    labelText: '${s['item_name']} (${s['unit'] ?? ''})',
                    helperText: '${s['balance']} left',
                  ),
                ),
              ),
            SwitchListTile(
              key: const Key('pack-big'),
              contentPadding: EdgeInsets.zero,
              value: _big,
              onChanged: (v) => setState(() => _big = v),
              title: const Text('Bigger pack for big families'),
            ),
            if (_big) ...[
              TextField(
                key: const Key('pack-big-from'),
                controller: _from,
                keyboardType: TextInputType.number,
                inputFormatters: familySizeFormatters,
                decoration: const InputDecoration(labelText: 'For families of how many people or more?'),
              ),
              Gaps.v8,
              for (final s in widget.stock)
                Padding(
                  padding: const EdgeInsets.only(bottom: Space.xs),
                  child: TextField(
                    key: Key('pack-big-${s['item_id']}'),
                    controller: _large[asInt(s['item_id'])],
                    keyboardType: TextInputType.number,
                    inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                    decoration: InputDecoration(
                      labelText: 'Big family: ${s['item_name']} (${s['unit'] ?? ''})',
                      helperText: 'Empty = same as the normal pack',
                    ),
                  ),
                ),
            ],
            if (_error != null) Text(_error!, style: const TextStyle(color: AppColors.danger)),
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
        FilledButton(onPressed: _save, child: const Text('Save')),
      ],
    );
  }
}

/// Used by tests and the list: any failed call shows the server's message.
String apiError(ApiResult r) => r.status == 0 ? 'Cannot reach the server' : r.errorText;
