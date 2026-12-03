// Module 10: CSWS Main Office screens, opened from its dashboard cards.
//
//   Distribution reviews   submitted reports (Accept / Needs clarification)
//   Returns to confirm     leftover sent back by barangays ("Return pending")
//   Complaints             "Report a problem" from families (CSWS only)
import 'package:flutter/material.dart';

import '../shared/api.dart' show ApiResult;
import '../shared/paginated_list.dart';
import '../shared/widgets.dart';
import 'distribute_screens.dart' show DistributionTile;
import 'distribution_report_screen.dart';
import 'family_common.dart';

Future<void> openDistributionReviews(BuildContext context) => Navigator.of(context)
    .push(MaterialPageRoute(builder: (_) => const DistributionReviewsScreen()));
Future<void> openReturnsToConfirm(BuildContext context) => Navigator.of(context)
    .push(MaterialPageRoute(builder: (_) => const ReturnsScreen()));
Future<void> openFamilyComplaints(BuildContext context) => Navigator.of(context)
    .push(MaterialPageRoute(builder: (_) => const ComplaintsScreen()));

/// A list screen with status chips over a paged list.
class _ChipsList extends StatefulWidget {
  final String title;
  final String path;
  final List<(String, String?)> chips;
  final Widget Function(BuildContext, Map, VoidCallback reload) row;
  final Widget empty;

  const _ChipsList({
    required this.title,
    required this.path,
    required this.chips,
    required this.row,
    required this.empty,
  });

  @override
  State<_ChipsList> createState() => _ChipsListState();
}

class _ChipsListState extends State<_ChipsList> {
  late String? _status = widget.chips.first.$2;
  late final c = PagedController(fetch: _fetch);

  Future<ApiResult> _fetch(int offset, int limit) => api.get(widget.path, query: {
    'limit': '$limit',
    'offset': '$offset',
    'status': ?_status,
  });

  @override
  void dispose() {
    c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(widget.title)),
      body: PagedListView(
        controller: c,
        header: [
          Wrap(
            spacing: Space.xs,
            children: [
              for (final (label, value) in widget.chips)
                ChoiceChip(
                  label: Text(label),
                  selected: _status == value,
                  onSelected: (_) {
                    setState(() => _status = value);
                    c.refresh(fetch: _fetch);
                  },
                ),
            ],
          ),
          Gaps.v8,
        ],
        itemBuilder: (context, m) => widget.row(context, m, c.reloadQuietly),
        empty: widget.empty,
        onRefresh: () => c.reloadQuietly(),
      ),
    );
  }
}

class DistributionReviewsScreen extends StatelessWidget {
  const DistributionReviewsScreen({super.key});

  @override
  Widget build(BuildContext context) => _ChipsList(
    title: 'Distribution reports',
    path: '/distributions',
    chips: const [
      ('To review', 'Submitted'),
      ('Needs clarification', 'Needs clarification'),
      ('Accepted', 'Accepted'),
      ('Ongoing', 'Ongoing'),
    ],
    row: (context, d, reload) => DistributionTile(d, onTap: () async {
      await openDistributionReport(context, asInt(d['distribution_id']));
      reload();
    }),
    empty: const EmptyView(icon: Icons.task_alt, title: 'Nothing to review'),
  );
}

class ReturnsScreen extends StatelessWidget {
  const ReturnsScreen({super.key});

  @override
  Widget build(BuildContext context) => _ChipsList(
    title: 'Returned leftovers',
    path: '/distribution-returns',
    chips: const [('Return pending', 'Pending'), ('Returned', 'Confirmed'), ('All', null)],
    row: (context, ret, reload) => Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Distribution #${ret['distribution_id']} · report #${ret['report_id']}',
            style: Theme.of(context).textTheme.labelLarge),
        // Confirmable here only after the report is accepted; the server
        // answers 409 otherwise, with that reason.
        ReturnCard(ret: ret, canConfirm: true, onConfirmed: reload),
        TextButton(
          onPressed: () => openDistributionReport(context, asInt(ret['distribution_id'])),
          child: const Text('Open the report'),
        ),
        Gaps.v8,
      ],
    ),
    empty: const EmptyView(icon: Icons.inventory_2_outlined, title: 'No returns waiting'),
  );
}

class ComplaintsScreen extends StatelessWidget {
  const ComplaintsScreen({super.key});

  @override
  Widget build(BuildContext context) => _ChipsList(
    title: 'Problems reported by families',
    path: '/beneficiary-complaints',
    chips: const [('Open', 'Open'), ('Resolved', 'Resolved'), ('All', null)],
    row: (context, c, reload) => _ComplaintCard(c, onResolved: reload),
    empty: const EmptyView(icon: Icons.sentiment_satisfied_alt, title: 'No problems reported'),
  );
}

class _ComplaintCard extends StatelessWidget {
  final Map c;
  final VoidCallback onResolved;
  const _ComplaintCard(this.c, {required this.onResolved});

  Future<void> _resolve(BuildContext context) async {
    final v = await formDialog(context, title: 'Resolve ${c['reference_no']}', confirm: 'Resolve', fields: const [
      DialogField('note', 'What was done (the family sees this)', multiline: true),
    ]);
    if (v == null || !context.mounted) return;
    final r = await act(context,
        () => api.post('/beneficiary-complaints/${c['complaint_id']}/resolve', body: {'resolution_note': v['note']}),
        success: 'Complaint resolved');
    if (r.ok) onResolved();
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final h = (c['household'] as Map?) ?? const {};
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(child: Text('${c['complaint_type']}', style: t.titleSmall)),
              StatusChip('${c['status']}'),
            ],
          ),
          Text('${c['reference_no']} · ${niceDate(c['created_at'])}'
              '${c['days_open'] != null ? ' · open ${c['days_open']} day${c['days_open'] == 1 ? '' : 's'}' : ''}',
              style: t.bodySmall),
          if (c['overdue'] == true)
            const Text('Waiting too long: please answer soon', style: TextStyle(color: AppColors.danger)),
          if (c['release'] is Map)
            Text('About ${(c['release'] as Map)['release_no']} · ${niceDate((c['release'] as Map)['released_at'])}'
                ' · to ${(c['release'] as Map)['receiver_name']}'
                '${(c['release'] as Map)['voided'] == true ? ' (cancelled)' : ''}', style: t.bodySmall),
          Gaps.v4,
          Text('${familyName(h)} · ${h['reference_no']} · ${h['barangay_name'] ?? ''}'
              '${h['phone'] != null ? ' · ${h['phone']}' : ''}'),
          if (c['note'] != null) Text('"${c['note']}"'),
          if (c['resolution_note'] != null) Text('Answer: ${c['resolution_note']}', style: t.bodySmall),
          if (c['status'] == 'Open')
            Align(
              alignment: Alignment.centerRight,
              child: TextButton(onPressed: () => _resolve(context), child: const Text('Resolve')),
            ),
        ],
      ),
    );
  }
}

/// CSWS Main Office dashboard section: families served per barangay and per
/// event, with cards that open reviews, returns and complaints. [data] is
/// the "beneficiaries" block of /dashboard/csws-main.
class CswsFamiliesSection extends StatelessWidget {
  final Map data;
  const CswsFamiliesSection({super.key, required this.data});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final perBarangay = ((data['per_barangay'] as List?) ?? const []).cast<Map>();
    final perEvent = ((data['per_event'] as List?) ?? const []).cast<Map>();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Families', style: t.titleMedium),
        Gaps.v8,
        StatCardGrid([
          StatCard(
            label: 'Reports to review',
            value: '${data['distributions_to_review'] ?? 0}',
            icon: Icons.fact_check_outlined,
            onTap: () => openDistributionReviews(context),
          ),
          StatCard(
            label: 'Returns to confirm',
            value: '${data['returns_pending'] ?? 0}',
            icon: Icons.assignment_return_outlined,
            onTap: () => openReturnsToConfirm(context),
          ),
          StatCard(
            label: 'Family complaints',
            value: '${data['open_complaints'] ?? 0}',
            icon: Icons.report_problem_outlined,
            onTap: () => openFamilyComplaints(context),
          ),
        ]),
        if (asInt(data['complaints_overdue']) > 0) ...[
          Gaps.v8,
          NoteBox.danger('${data['complaints_overdue']} family complaint(s) open for a week or more.',
              action: TextButton(onPressed: () => openFamilyComplaints(context), child: const Text('Open complaints'))),
        ],
        if (asInt(data['held_leftovers_overdue']) > 0) ...[
          Gaps.v8,
          NoteBox.warning('${data['held_leftovers_overdue']} barangay(s) kept leftovers past the hold deadline. '
              'Ask them to send the goods back.',
              action: TextButton(onPressed: () => openDistributionReviews(context), child: const Text('Open reports'))),
        ],
        if (asInt(data['reports_over_affected']) > 0) ...[
          Gaps.v8,
          NoteBox.warning('${data['reports_over_affected']} report(s) have more families registered than the '
              'affected count. Check for duplicates.'),
        ],
        Gaps.v12,
        FamiliesServedBar(
          title: 'All barangays',
          served: asInt(data['families_served']),
          affected: data['affected_families'] == null ? null : asInt(data['affected_families']),
        ),
        for (final b in perBarangay) ...[
          Gaps.v8,
          FamiliesServedBar(
            title: '${b['barangay_name']}',
            served: asInt(b['families_served']),
            affected: b['affected_families'] == null ? null : asInt(b['affected_families']),
          ),
        ],
        if (perEvent.isNotEmpty) ...[
          Gaps.v12,
          Text('Per disaster event', style: t.titleSmall),
          for (final e in perEvent) ...[
            Gaps.v8,
            FamiliesServedBar(
              title: '${e['event_name']}',
              served: asInt(e['families_served']),
              affected: e['affected_families'] == null ? null : asInt(e['affected_families']),
            ),
          ],
        ],
      ],
    );
  }
}

/// CSWS Disaster Unit dashboard section (manuscript 7.2 / 4.1): counts only,
/// per disaster event and per report. Loads GET /dashboard/beneficiaries.
/// It sits inside the dashboard's own scrolling list, so it loads by itself
/// (Loader's full-screen skeleton and error lists cannot nest in a list).
class BeneficiaryCountsSection extends StatefulWidget {
  const BeneficiaryCountsSection({super.key});

  @override
  State<BeneficiaryCountsSection> createState() => _BeneficiaryCountsSectionState();
}

class _BeneficiaryCountsSectionState extends State<BeneficiaryCountsSection> {
  Map? _m;
  bool _failed = false;

  @override
  void initState() {
    super.initState();
    api.get('/dashboard/beneficiaries').then((r) {
      if (!mounted) return;
      setState(() {
        if (r.ok && r.json is Map) {
          _m = r.json as Map;
        } else {
          _failed = true;
        }
      });
    });
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final m = _m;
    if (_failed) return const SizedBox.shrink();
    if (m == null) {
      return const Padding(
        padding: EdgeInsets.all(Space.md),
        child: Center(child: CircularProgressIndicator()),
      );
    }
    final events = ((m['per_event'] as List?) ?? const []).cast<Map>();
    final reports = ((m['per_report'] as List?) ?? const []).cast<Map>();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Families served', style: t.titleMedium),
        Text('Registered ${m['registered']} · Verified ${m['verified']}', style: t.bodySmall),
        Gaps.v8,
        FamiliesServedBar(
          title: 'All reports',
          served: asInt(m['families_served']),
          affected: m['affected_families'] == null ? null : asInt(m['affected_families']),
        ),
        for (final e in events) ...[
          Gaps.v8,
          FamiliesServedBar(
            title: '${e['event_name']}',
            served: asInt(e['families_served']),
            affected: e['affected_families'] == null ? null : asInt(e['affected_families']),
          ),
        ],
        if (reports.isNotEmpty) ...[
          Gaps.v12,
          Text('Per report', style: t.titleSmall),
          for (final r in reports)
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              title: Text('${r['report_label']}'),
              subtitle: Text('Registered ${r['registered']} · Verified ${r['verified']}'),
              trailing: Text('${r['label']}'),
            ),
        ],
      ],
    );
  }
}
