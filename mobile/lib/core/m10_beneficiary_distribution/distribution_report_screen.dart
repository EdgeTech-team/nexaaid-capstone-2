// Module 10: the distribution report (worked out by the server).
//
// Barangay Receiving Representative: remarks, the leftover choice and an
// optional proof photo, then Submit. After "Needs clarification" only those
// three change (no releases, cancelled releases or pack changes), then
// Submit again. Accepted with "Held for next round" and stock left: Resume
// (until the hold deadline), or "Send leftovers back to CSWS" at any time.
// Plain warnings at the top (many walk-ins, many cancelled releases, goods
// given again, more families than the report's affected count).
//
// CSWS Main Office: Accept, or Needs clarification (a note is required).
// "Return to CSWS": the return shows "Return pending" until CSWS Main Office
// confirms it with what it counted (a reason when different), after the
// report is accepted.
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../shared/api.dart' show Roles;
import '../shared/upload_field.dart';
import '../shared/widgets.dart';
import 'family_common.dart';

Future<void> openDistributionReport(BuildContext context, int id) => Navigator.of(context)
    .push(MaterialPageRoute(builder: (_) => DistributionReportScreen(id: id)));

const leftoverChoices = ['Held for next round', 'Return to CSWS'];

class DistributionReportScreen extends StatefulWidget {
  final int id;
  const DistributionReportScreen({super.key, required this.id});

  @override
  State<DistributionReportScreen> createState() => _DistributionReportScreenState();
}

class _DistributionReportScreenState extends State<DistributionReportScreen> {
  Map? _r;
  String? _error;
  final _remarks = TextEditingController();
  String? _leftover;
  UploadedFile? _proof;
  bool _busy = false;

  bool get _rep => api.role == Roles.barangay;
  bool get _csws => api.role == Roles.cswsMain;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final r = await api.get('/distributions/${widget.id}/report');
    if (!mounted) return;
    setState(() {
      if (r.ok) {
        _r = r.json as Map;
        _remarks.text = '${_r!['remarks'] ?? ''}';
        _leftover = _r!['leftover_action'] as String?;
        _error = null;
      } else {
        _error = r.errorText;
      }
    });
  }

  Future<void> _post(String path, Map<String, dynamic> body, String done) async {
    setState(() => _busy = true);
    final r = await act(context, () => api.post(path, body: body), success: done);
    if (!mounted) return;
    setState(() => _busy = false);
    if (r.ok) {
      setState(() {
        _r = r.json as Map;
        _leftover = _r!['leftover_action'] as String?;
      });
    }
  }

  Future<void> _submit() => _post('/distributions/${widget.id}/submit', {
    if (_remarks.text.trim().isNotEmpty) 'remarks': _remarks.text.trim(),
    if (_leftover != null) 'leftover_action': _leftover,
    if (_proof != null) 'proof_photo_file_id': _proof!.fileId,
  }, 'Report sent to CSWS');

  Future<void> _clarify() async {
    final v = await formDialog(context, title: 'What needs clarification?', confirm: 'Send', fields: const [
      DialogField('note', 'Note to the barangay', multiline: true),
    ]);
    if (v != null) {
      await _post('/distributions/${widget.id}/review',
          {'decision': 'Needs clarification', 'note': v['note']}, 'Sent back to the barangay');
    }
  }

  static bool _holdPassed(Map r) {
    final until = DateTime.tryParse('${r['hold_until']}');
    return until != null && until.isBefore(DateTime.now());
  }

  Future<void> _returnLeftovers() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Send the leftovers back to CSWS?'),
        content: const Text('They can no longer be given out here. CSWS counts them when they arrive.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Not now')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Send back')),
        ],
      ),
    );
    if (ok == true && mounted) {
      await _post('/distributions/${widget.id}/return-leftovers', const {}, 'Leftovers will go back to CSWS');
    }
  }

  @override
  Widget build(BuildContext context) {
    final r = _r;
    return Scaffold(
      appBar: AppBar(title: Text('Report · Distribution #${widget.id}')),
      body: r == null
          ? Center(child: _error != null ? Text(_error!) : const CircularProgressIndicator())
          : RefreshIndicator(onRefresh: _load, child: _body(context, r)),
    );
  }

  Widget _body(BuildContext context, Map r) {
    final t = Theme.of(context).textTheme;
    final status = '${r['status']}';
    final editable = _rep && (status == 'Ongoing' || status == 'Needs clarification');
    final leftover = asInt(r['leftover_total']);
    final ret = r['return'] as Map?;
    return ListView(
      padding: Space.page,
      children: [
        Row(
          children: [
            Expanded(child: Text('${r['report_label'] ?? ''}', style: t.titleMedium)),
            StatusChip(status),
          ],
        ),
        Text('${r['barangay_name'] ?? ''} · Delivery #${r['delivery_id']}', style: t.bodySmall),
        for (final w in ((r['warnings'] as List?) ?? const []).cast<String>()) ...[
          Gaps.v8,
          NoteBox.warning(w),
        ],
        if (status == 'Needs clarification' && r['review_note'] != null) ...[
          Gaps.v12,
          NoteBox.warning('CSWS asks: ${r['review_note']}'),
        ],
        Gaps.v16,
        FamiliesServedBar(
          served: asInt(r['families_served']),
          affected: r['affected_families'] == null ? null : asInt(r['affected_families']),
        ),
        Text('Registered ${r['registered']} · Verified ${r['verified']}'),
        if (asInt(r['extra_care_served']) > 0)
          Text('${r['extra_care_served']} families served needed extra care (seniors, disability, '
              'mothers, small children).', style: t.bodySmall),
        Gaps.v16,
        Text('Items', style: t.titleMedium),
        Table(
          columnWidths: const {0: FlexColumnWidth(3)},
          children: [
            TableRow(children: [
              for (final h in ['Item', 'Received', 'Given', 'Returned', 'Left']) Text(h, style: t.labelMedium),
            ]),
            for (final i in (r['items'] as List).cast<Map>())
              TableRow(children: [
                Text('${i['item_name']} (${i['unit'] ?? ''})'),
                Text('${i['received']}'),
                Text('${i['released']}'),
                Text('${i['returned']}'),
                Text('${i['balance']}'),
              ]),
          ],
        ),
        Gaps.v16,
        Wrap(
          spacing: Space.md,
          runSpacing: Space.xs,
          children: [
            Text('Walk-ins ${r['walk_ins']}'),
            Text('Received for the family ${r['proxies']}'),
            Text('Given again ${(r['overrides'] as List).length}'),
            Text('Cancelled ${r['void_count']}'),
          ],
        ),
        for (final o in (r['overrides'] as List).cast<Map>())
          Text('• Given again ${o['release_no']} (${o['household_reference_no']}): ${o['reason']}', style: t.bodySmall),
        for (final v in (r['voids'] as List).cast<Map>())
          Text('• Cancelled ${v['release_no']}: ${v['reason']}', style: t.bodySmall),
        if (((r['walk_in_list'] as List?) ?? const []).isNotEmpty) ...[
          Gaps.v16,
          Text('Walk-in families (${(r['walk_in_list'] as List).length})', style: t.titleSmall),
          for (final w in (r['walk_in_list'] as List).cast<Map>())
            Text('• ${familyName(w)} · ${w['reference_no']}'
                '${w['sitio_name'] != null ? ' · ${w['sitio_name']}' : ''}'
                '${w['has_id_photo'] == true ? '' : ' · No ID: ${w['no_id_reason'] ?? 'no reason given'}'}'),
        ],
        Gaps.v16,
        Text('Verified families who did not receive (${(r['not_served'] as List).length})', style: t.titleSmall),
        for (final h in (r['not_served'] as List).cast<Map>())
          Text('• ${familyName(h)} · ${h['reference_no']}${h['sitio_name'] != null ? ' · ${h['sitio_name']}' : ''}'
              '${h['needs_extra_care'] == true ? ' · extra care' : ''}'),
        if (ret != null) ...[
          Gaps.v16,
          ReturnCard(ret: ret, canConfirm: _csws && status == 'Accepted', onConfirmed: _load),
        ],
        Gaps.v24,
        if (editable) ...[
          Text('Your report', style: t.titleMedium),
          Gaps.v8,
          AppTextField(controller: _remarks, label: 'Remarks', maxLines: 3),
          if (leftover > 0) ...[
            Gaps.v12,
            Text('$leftover left over. What happens to it?'),
            RadioGroup<String>(
              groupValue: _leftover,
              onChanged: (v) => setState(() => _leftover = v),
              child: Column(
                children: [
                  for (final c in leftoverChoices) RadioListTile<String>(value: c, title: Text(c)),
                ],
              ),
            ),
          ],
          UploadField(
            label: r['has_proof_photo'] == true ? 'Replace the proof photo (optional)' : 'Proof photo (optional)',
            purpose: 'distribution_proof',
            allowPdf: false,
            onChanged: (f) => setState(() => _proof = f),
          ),
          Gaps.v12,
          AppButton(
            status == 'Needs clarification' ? 'Send the report again' : 'Finish and send to CSWS',
            icon: Icons.send,
            expand: true,
            large: true,
            loading: _busy,
            onPressed: leftover > 0 && _leftover == null ? null : _submit,
          ),
        ] else if (r['remarks'] != null) ...[
          Text('Remarks', style: t.titleSmall),
          Text('${r['remarks']}'),
        ],
        if (status == 'Accepted' && r['leftover_action'] == 'Held for next round' && leftover > 0) ...[
          Gaps.v12,
          if (r['hold_until'] != null)
            _holdPassed(r)
                ? NoteBox.danger('The leftovers could be held until ${niceDate(r['hold_until'])}. '
                    'Send them back to CSWS now.')
                : NoteBox.warning('Leftovers are held until ${niceDate(r['hold_until'])}. '
                    'Give them out before then, or send them back to CSWS.'),
          if (_rep) ...[
            if (!_holdPassed(r)) ...[
              Gaps.v12,
              AppButton('Resume: give out the held leftovers', icon: Icons.replay, expand: true, loading: _busy,
                  onPressed: () => _post('/distributions/${widget.id}/resume', const {}, 'Distribution resumed')),
            ],
            Gaps.v8,
            AppButton('Send leftovers back to CSWS', icon: Icons.assignment_return_outlined, expand: true,
                variant: AppButtonVariant.secondary, loading: _busy, onPressed: _returnLeftovers),
          ],
        ],
        if (_csws && status == 'Submitted') ...[
          Gaps.v12,
          AppButton('Accept report', icon: Icons.check, expand: true, loading: _busy,
              onPressed: () => _post('/distributions/${widget.id}/review', {'decision': 'Accepted'}, 'Report accepted')),
          Gaps.v8,
          AppButton('Needs clarification', icon: Icons.help_outline, expand: true,
              variant: AppButtonVariant.secondary, onPressed: _clarify),
        ],
        Gaps.v32,
      ],
    );
  }
}

/// A leftover return: "Return pending" until CSWS Main Office confirms it.
class ReturnCard extends StatelessWidget {
  final Map ret;
  final bool canConfirm;
  final VoidCallback onConfirmed;
  const ReturnCard({super.key, required this.ret, required this.canConfirm, required this.onConfirmed});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final pending = ret['status'] == 'Pending';
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(child: Text('Leftover returned to CSWS', style: t.titleSmall)),
              StatusChip(pending ? 'Pending' : '${ret['status']}', label: '${ret['label']}'),
            ],
          ),
          for (final i in (ret['items'] as List).cast<Map>())
            Text('• ${i['expected_quantity']} ${i['unit'] ?? ''} ${i['item_name']}'
                '${i['counted_quantity'] != null ? ' · counted ${i['counted_quantity']}' : ''}'
                '${i['discrepancy_reason'] != null ? ' (${i['discrepancy_reason']})' : ''}'),
          if (canConfirm && pending) ...[
            Gaps.v8,
            AppButton('Confirm returned goods', icon: Icons.inventory, onPressed: () async {
              final ok = await confirmReturn(context, ret);
              if (ok) onConfirmed();
            }),
          ],
        ],
      ),
    );
  }
}

/// CSWS Main Office counts the returned goods. Returns true when saved.
Future<bool> confirmReturn(BuildContext context, Map ret) async {
  final saved = await showDialog<bool>(context: context, builder: (_) => _ConfirmReturnDialog(ret: ret));
  return saved == true;
}

class _ConfirmReturnDialog extends StatefulWidget {
  final Map ret;
  const _ConfirmReturnDialog({required this.ret});

  @override
  State<_ConfirmReturnDialog> createState() => _ConfirmReturnDialogState();
}

class _ConfirmReturnDialogState extends State<_ConfirmReturnDialog> {
  late final _lines = (widget.ret['items'] as List).cast<Map>();
  late final _count = {
    for (final i in _lines) asInt(i['item_id']): TextEditingController(text: '${i['expected_quantity']}'),
  };
  late final _reason = {for (final i in _lines) asInt(i['item_id']): TextEditingController()};
  String? _error;
  bool _busy = false;

  Future<void> _save() async {
    final items = <Map<String, dynamic>>[];
    for (final i in _lines) {
      final id = asInt(i['item_id']);
      final n = int.tryParse(_count[id]!.text.trim());
      if (n == null) {
        setState(() => _error = 'Type what you counted for ${i['item_name']}.');
        return;
      }
      final reason = _reason[id]!.text.trim();
      if (n != asInt(i['expected_quantity']) && reason.isEmpty) {
        setState(() => _error = 'Give a reason for ${i['item_name']}: the count is different.');
        return;
      }
      items.add({'item_id': id, 'counted_quantity': n, if (reason.isNotEmpty) 'reason': reason});
    }
    setState(() => _busy = true);
    final r = await act(context, () => api.post('/distribution-returns/${widget.ret['return_id']}/confirm',
        body: {'items': items}), success: 'Returned goods added to the inventory');
    if (!mounted) return;
    setState(() => _busy = false);
    if (r.ok) Navigator.pop(context, true);
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Count the returned goods'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text('They are added to the report\'s inventory when you confirm.'),
            for (final i in _lines) ...[
              Gaps.v8,
              TextField(
                controller: _count[asInt(i['item_id'])],
                keyboardType: TextInputType.number,
                inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                decoration: InputDecoration(
                  labelText: '${i['item_name']} counted (${i['unit'] ?? ''})',
                  helperText: 'Sent back: ${i['expected_quantity']}',
                ),
              ),
              TextField(
                controller: _reason[asInt(i['item_id'])],
                decoration: const InputDecoration(labelText: 'Reason if different'),
              ),
            ],
            if (_error != null) ...[Gaps.v8, Text(_error!, style: const TextStyle(color: AppColors.danger))],
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
        FilledButton(onPressed: _busy ? null : _save, child: const Text('Confirm')),
      ],
    );
  }
}
