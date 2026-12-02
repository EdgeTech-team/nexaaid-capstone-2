// Module 10: the Barangay Receiving Representative's "Families" tab:
// Beneficiaries (verify families) and Distribute (give goods, reports).
// The "new families registered" notification opens Beneficiaries on that
// report, Pending only (HomeTarget('Families', view: 'pending', id: report)).
import 'package:flutter/material.dart';

import '../shared/home_nav.dart';
import '../shared/widgets.dart';
import 'beneficiaries_view.dart';
import 'distribute_screens.dart';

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
      default:
        _view = 'list';
    }
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(Space.md, Space.md, Space.md, 0),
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
                  key: ValueKey('list-$_reportId-$_filter'),
                  reportId: _reportId,
                  initialFilter: _filter,
                )
              : const DistributeView(),
        ),
      ],
    );
  }
}
