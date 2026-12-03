// Module 10: the Barangay Receiving Representative's "Families" tab:
// Beneficiaries (verify families) and Distribute (give goods, reports).
// The "new families registered" notification opens Beneficiaries on that
// report, Pending only (HomeTarget('Families', view: 'pending', id: report)).
// "Scan family QR" sits on top, like CSWS Receive's "Scan QR code": the
// family opens at once (giving goods when a distribution is Ongoing for its
// disaster, otherwise its record). HomeTarget('Families', view: 'scan')
// opens the camera straight away.
import 'package:flutter/material.dart';

import '../shared/home_nav.dart';
import '../shared/widgets.dart';
import 'beneficiaries_view.dart';
import 'distribute_screens.dart';
import 'family_scan.dart';

class FamiliesTab extends StatefulWidget {
  const FamiliesTab({super.key});

  @override
  State<FamiliesTab> createState() => _FamiliesTabState();
}

class _FamiliesTabState extends State<FamiliesTab> with HomeTargetListener<FamiliesTab> {
  String _view = 'list';
  int? _reportId;
  String? _filter;

  @override
  String get homeTab => 'Families';

  @override
  void applyHomeTarget(HomeTarget target) {
    switch (target.view) {
      case 'pending':
        _view = 'list';
        _filter = 'Pending';
        _reportId = target.id;
      case 'distribute':
        _view = 'distribute';
      case 'scan':
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) _scan();
        });
      default:
        _view = 'list';
    }
  }

  int _refresh = 0;

  Future<void> _scan() async {
    await scanAndOpenFamily(context);
    // The family may have been verified or given goods: reload the view.
    if (mounted) setState(() => _refresh++);
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(Space.md, Space.md, Space.md, 0),
          child: ScanFamilyButton(onPressed: _scan),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(Space.md, Space.sm, Space.md, 0),
          child: SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'list', icon: Icon(Icons.family_restroom), label: Text('Beneficiaries')),
              ButtonSegment(value: 'distribute', icon: Icon(Icons.volunteer_activism), label: Text('Distribute')),
            ],
            selected: {_view},
            onSelectionChanged: (s) => setState(() => _view = s.first),
          ),
        ),
        Expanded(
          child: _view == 'list'
              ? BeneficiariesView(
                  key: ValueKey('list-$_reportId-$_filter-$_refresh'),
                  reportId: _reportId,
                  initialFilter: _filter,
                )
              : DistributeView(key: ValueKey('distribute-$_refresh')),
        ),
      ],
    );
  }
}
