// Module 10 (defense revision, Dec 2026): beneficiary distribution.
//
// Shared words and small widgets for the family screens. Public screens use
// plain, short sentences: many families read them on a phone at an
// evacuation center.
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../shared/input_formatters.dart' show phoneFormatters;
import '../shared/validators.dart';
import '../shared/widgets.dart';

/// Data Privacy Act (RA 10173) notice on the registration form. Matches what
/// the backend does: the ID photo is deleted after the list closes, names and
/// numbers are never shown to donors or the public.
const familyPrivacyNotice =
    'We use your name, phone number and ID photo only to check your family '
    'and give you relief goods. Only your barangay and CSWS can see them. '
    'Donors and the public see numbers only, never names. Your ID photo is '
    'deleted after this disaster\'s list is closed. (Data Privacy Act, '
    'RA 10173)';

/// A household status in plain words for the family.
String familyStatusWords(String? status) => switch (status) {
  'Pending' => 'Waiting for your barangay to check',
  'Verified' => 'Checked by your barangay',
  'Rejected' => 'Not accepted',
  _ => status ?? '',
};

/// The same status for staff (short).
String householdStatusLabel(String? status) => status ?? '';

int asInt(Object? v) => (v as num?)?.toInt() ?? int.tryParse('$v') ?? 0;

/// "5 kg Rice" from {'item_name','unit','quantity'}.
String itemLine(Map i) {
  final unit = (i['unit'] as String?)?.trim();
  final qty = i['quantity'] ?? i['expected_quantity'];
  return [
    '$qty',
    if (unit != null && unit.isNotEmpty) unit,
    '${i['item_name'] ?? 'Item'}',
  ].join(' ');
}

/// The household's full name.
String familyName(Map h) => '${h['first_name'] ?? ''} ${h['family_name'] ?? ''}'.trim();

/// A big, readable reference number (selectable, so it can be copied).
class ReferenceText extends StatelessWidget {
  final String reference;
  const ReferenceText(this.reference, {super.key});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return SelectableText(
      reference,
      textAlign: TextAlign.center,
      style: t.headlineSmall?.copyWith(
        fontWeight: FontWeight.w800,
        letterSpacing: 1.5,
        fontFamily: 'monospace',
      ),
    );
  }
}

/// Amber for warnings (the design tokens have no warning color).
const warningColor = Color(0xFFB26A00);

/// A coloured note (warning, error, info) used across the module.
class NoteBox extends StatelessWidget {
  final String text;
  final IconData icon;
  final Color color;
  final Widget? action;

  const NoteBox(
    this.text, {
    super.key,
    this.icon = Icons.info_outline,
    this.color = AppColors.harbor,
    this.action,
  });

  const NoteBox.warning(String text, {Key? key, Widget? action})
    : this(text, key: key, icon: Icons.warning_amber_rounded, color: warningColor, action: action);

  const NoteBox.danger(String text, {Key? key, Widget? action})
    : this(text, key: key, icon: Icons.block, color: AppColors.danger, action: action);

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(Radii.md),
        border: Border.all(color: color.withValues(alpha: 0.5)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, color: color),
          Gaps.h12,
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(text),
                if (action != null) ...[Gaps.v8, action!],
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// "2 of 15 families served" as a progress row (counts only).
class FamiliesServedBar extends StatelessWidget {
  final int served;
  final int? affected;
  final String? title;
  const FamiliesServedBar({super.key, required this.served, this.affected, this.title});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final of = affected == null ? '—' : '$affected';
    final share = affected == null || affected == 0 ? 0.0 : (served / affected!).clamp(0.0, 1.0);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (title != null) Text(title!, style: t.titleSmall),
        Text('$served of $of families served', style: t.bodyMedium),
        Gaps.v4,
        LinearProgressIndicator(value: share, minHeight: 6),
      ],
    );
  }
}

/// Donor My giving (Module 10): "A delivery carrying your donation reached
/// N families in (barangay)." from GET /donations/mine (families_reached).
/// Shows nothing until a delivery with the donor's goods reached a family.
class FamiliesReachedLines extends StatefulWidget {
  const FamiliesReachedLines({super.key});

  @override
  State<FamiliesReachedLines> createState() => _FamiliesReachedLinesState();
}

class _FamiliesReachedLinesState extends State<FamiliesReachedLines> {
  List<Map> _rows = const [];

  @override
  void initState() {
    super.initState();
    api.get('/donations/mine').then((r) {
      if (!mounted || !r.ok || r.json is! Map) return;
      final rows = (r.json as Map)['families_reached'];
      if (rows is List) setState(() => _rows = rows.cast<Map>());
    });
  }

  @override
  Widget build(BuildContext context) {
    if (_rows.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: Space.md),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final r in _rows)
            NoteBox('${r['message']}', icon: Icons.family_restroom, color: AppColors.success),
        ],
      ),
    );
  }
}


/// A walk-in's lookup PIN: digits only, 6 at most.
final pinFormatters = <TextInputFormatter>[
  FilteringTextInputFormatter.digitsOnly,
  LengthLimitingTextInputFormatter(6),
];

String? pinRule(String? v) =>
    RegExp(r'^\d{6}$').hasMatch((v ?? '').trim()) ? null : 'Enter the 6-digit PIN';

/// People in one family: 1 to 50, the backend's MAX_MEMBERS (and the
/// database check). The field takes digits only, 2 at most.
const maxFamilyMembers = 50;

final familySizeFormatters = <TextInputFormatter>[
  FilteringTextInputFormatter.digitsOnly,
  LengthLimitingTextInputFormatter(2),
];

String? familySizeRule(String? v) {
  final n = int.tryParse((v ?? '').trim());
  return n == null || n < 1 || n > maxFamilyMembers
      ? 'Enter a number from 1 to $maxFamilyMembers'
      : null;
}

/// A claimant's relationship to the family head, exactly the backend's
/// RELATIONSHIPS (m10 schemas.py): the form shows these in a dropdown.
const familyRelationships = [
  'Wife', 'Husband', 'Son', 'Daughter', 'Father', 'Mother', 'Brother', 'Sister',
  'Grandfather', 'Grandmother', 'Grandson', 'Granddaughter',
  'Son-in-law', 'Daughter-in-law', 'Uncle', 'Aunt', 'Nephew', 'Niece', 'Cousin',
  'Other relative',
];

/// An optional phone field (walk-ins): empty is fine, otherwise 09XXXXXXXXX.
String? optionalPhoneRule(String? v) =>
    (v ?? '').trim().isEmpty ? null : Validators.phMobile(v);

/// "Add / change phone number": returns 09XXXXXXXXX, or null when cancelled.
/// Same input rules as every other phone field (11 digits, digits only).
Future<String?> askPhone(BuildContext context, {String title = 'Add a phone number'}) {
  final controller = TextEditingController();
  final form = GlobalKey<FormState>();
  return showDialog<String>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: Text(title),
      content: Form(
        key: form,
        child: TextFormField(
          key: const Key('ask-phone'),
          controller: controller,
          autofocus: true,
          keyboardType: TextInputType.phone,
          maxLength: 11,
          inputFormatters: phoneFormatters,
          decoration: const InputDecoration(labelText: 'Phone number', hintText: '09171234567'),
          validator: Validators.phMobile,
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
        FilledButton(
          onPressed: () {
            if (form.currentState!.validate()) Navigator.pop(ctx, controller.text.trim());
          },
          child: const Text('Save'),
        ),
      ],
    ),
  );
}

/// Sitios of one barangay from /lookups (demo seed: Sitio 1 to Sitio 10).
List<Map> sitiosOf(List<Map> sitios, int? barangayId) =>
    sitios.where((s) => asInt(s['barangay_id']) == barangayId).toList();

/// A fresh id for one save (a release, a walk-in). Sent as client_ref: when
/// the answer is lost on a weak signal, saving again with the same id gives
/// back what was already saved instead of a second copy.
String newClientRef() {
  final r = Random.secure();
  return List.generate(16, (_) => r.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
}

/// Who needs extra care (DSWD DAFAC). Families with any are served first.
class CareCounts {
  final seniors = TextEditingController();
  final pwd = TextEditingController();
  final mothers = TextEditingController();
  final under5 = TextEditingController();

  static int _n(TextEditingController c) => int.tryParse(c.text.trim()) ?? 0;

  Map<String, int> body() => {
    'senior_count': _n(seniors),
    'pwd_count': _n(pwd),
    'pregnant_lactating_count': _n(mothers),
    'child_under5_count': _n(under5),
  };

  void dispose() {
    for (final c in [seniors, pwd, mothers, under5]) {
      c.dispose();
    }
  }
}

/// The four extra-care fields. Each must be at most the people in the family
/// ([members]); empty counts as 0.
class CareCountsFields extends StatelessWidget {
  final CareCounts counts;
  final TextEditingController members;
  final String title;
  const CareCountsFields({
    super.key,
    required this.counts,
    required this.members,
    this.title = 'Does anyone need extra care? (optional)',
  });

  String? _rule(String? v) {
    final n = int.tryParse((v ?? '').trim()) ?? 0;
    final all = int.tryParse(members.text.trim());
    return all != null && n > all ? 'More than the $all people in the family' : null;
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    Widget field(TextEditingController c, String label, String key) => Expanded(
      child: AppTextField(
        key: Key(key),
        controller: c,
        label: label,
        hint: '0',
        keyboardType: TextInputType.number,
        inputFormatters: familySizeFormatters,
        validator: _rule,
      ),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(title, style: t.titleSmall),
        Text('How many? These families get their goods first.', style: t.bodySmall),
        Gaps.v8,
        Row(children: [
          field(counts.seniors, 'Seniors (60+)', 'care-seniors'),
          Gaps.h8,
          field(counts.pwd, 'With disability', 'care-pwd'),
        ]),
        Gaps.v8,
        Row(children: [
          field(counts.mothers, 'Pregnant or nursing', 'care-mothers'),
          Gaps.h8,
          field(counts.under5, 'Children under 5', 'care-under5'),
        ]),
      ],
    );
  }
}

/// "2 seniors · 1 with disability" for a family that needs extra care, or
/// null when nobody does.
String? extraCareLine(Map h) {
  String part(String key, String one, String many) {
    final n = asInt(h[key]);
    return n == 0 ? '' : '$n ${n == 1 ? one : many}';
  }
  final parts = [
    part('senior_count', 'senior', 'seniors'),
    part('pwd_count', 'with disability', 'with disability'),
    part('pregnant_lactating_count', 'pregnant or nursing', 'pregnant or nursing'),
    part('child_under5_count', 'child under 5', 'children under 5'),
  ].where((p) => p.isNotEmpty).toList();
  if (parts.isEmpty) return h['needs_extra_care'] == true ? 'Needs extra care' : null;
  return parts.join(' · ');
}

/// A small "Extra care" tag with what the family needs.
class ExtraCareTag extends StatelessWidget {
  final Map h;
  const ExtraCareTag(this.h, {super.key});

  @override
  Widget build(BuildContext context) {
    final line = extraCareLine(h);
    if (line == null) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 2),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          const Icon(Icons.accessible, size: 16, color: AppColors.harbor),
          Gaps.h4,
          Flexible(
            child: Text('Extra care: $line',
                style: const TextStyle(color: AppColors.harbor, fontWeight: FontWeight.w600)),
          ),
        ],
      ),
    );
  }
}

/// The two things the rep confirms before a family is verified (the backend
/// refuses without both).
const verifyCheckIdentity = 'I saw a valid ID, or a barangay official knows them';
const verifyCheckLivesHere = 'They live in this barangay and were affected';

Map<String, bool> verifyChecksBody() => const {'identity_checked': true, 'lives_in_area': true};

/// Verify dialog: both boxes must be ticked. Returns true when confirmed.
Future<bool> askVerifyChecks(BuildContext context) async {
  final ok = await showDialog<bool>(context: context, builder: (_) => const _VerifyChecksDialog());
  return ok == true;
}

class _VerifyChecksDialog extends StatefulWidget {
  const _VerifyChecksDialog();

  @override
  State<_VerifyChecksDialog> createState() => _VerifyChecksDialogState();
}

class _VerifyChecksDialogState extends State<_VerifyChecksDialog> {
  bool _id = false, _here = false;

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Verify this family?'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          CheckboxListTile(
            key: const Key('verify-identity'),
            contentPadding: EdgeInsets.zero,
            value: _id,
            onChanged: (v) => setState(() => _id = v ?? false),
            title: const Text(verifyCheckIdentity),
            controlAffinity: ListTileControlAffinity.leading,
          ),
          CheckboxListTile(
            key: const Key('verify-lives-here'),
            contentPadding: EdgeInsets.zero,
            value: _here,
            onChanged: (v) => setState(() => _here = v ?? false),
            title: const Text(verifyCheckLivesHere),
            controlAffinity: ListTileControlAffinity.leading,
          ),
        ],
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Not now')),
        FilledButton(
          onPressed: _id && _here ? () => Navigator.pop(context, true) : null,
          child: const Text('Verify'),
        ),
      ],
    );
  }
}

/// An optional ID card number: only a scrambled copy is kept, to catch the
/// same person registering twice.
String? idNumberRule(String? v) {
  final s = (v ?? '').trim();
  if (s.isEmpty) return null;
  return s.replaceAll(RegExp(r'[^A-Za-z0-9]'), '').length < 4
      ? 'Type the number as printed on the card, or leave it empty'
      : null;
}
