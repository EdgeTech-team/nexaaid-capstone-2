// Module 10: the public family screens on the landing page (no account).
//
//   Register your family      POST /public/beneficiaries
//   Check my relief status    POST /public/beneficiaries/status
//   Report a problem          POST /public/beneficiaries/complaints
//
// Plain, short words: many families read this on a phone at an evacuation
// center. The status page shows the family's QR (its reference number only)
// with "Save as image", like the donation QR (manuscript 3.1 item 6). A
// walk-in's PIN is never shown again; the page only reminds them to keep it.
import 'dart:convert';

import 'package:flutter/material.dart';

import '../m4_donation_management/qr_save.dart';
import '../m5_inventory/csws_screens.dart' show ScannerPage;
import '../shared/input_formatters.dart' show phoneFormatters;
import '../shared/upload_field.dart';
import '../shared/validators.dart';
import '../shared/widgets.dart';
import 'family_common.dart';
import 'family_scan.dart' show familyReference;

const _qrSubtitle = 'Family relief QR';
const _qrInstruction = 'Show this at the barangay when goods are given out.';

Future<String?> _myQrCamera(BuildContext context) => Navigator.of(context).push<String>(
  MaterialPageRoute(
    builder: (_) => const ScannerPage(
      title: 'Scan your family QR',
      prompt: 'Point the camera at your family relief QR',
    ),
  ),
);

/// "My relief status": opens the camera (or a saved QR picture) and returns
/// the scanned text (null = closed). Widget tests replace it, then call
/// [resetMyFamilyScanner].
Future<String?> Function(BuildContext context) scanMyFamilyQr = _myQrCamera;

@visibleForTesting
void resetMyFamilyScanner() => scanMyFamilyQr = _myQrCamera;

/// What to tell the family when [raw] is not their relief QR.
String notMyFamilyQr(String raw) => raw.trim().toUpperCase().startsWith('DON-')
    ? 'That is a donation QR. Scan your family relief QR (it starts with BEN-).'
    : 'That is not a family relief QR. Scan the QR you got when you registered.';

Future<void> openRegisterFamily(BuildContext context) => Navigator.of(context)
    .push(MaterialPageRoute(builder: (_) => const RegisterFamilyScreen()));

Future<void> openCheckStatus(BuildContext context, {String? reference}) =>
    Navigator.of(context).push(
      MaterialPageRoute(builder: (_) => CheckStatusScreen(reference: reference)),
    );

// ---------------------------------------------------------------------------
// Register your family
// ---------------------------------------------------------------------------
class RegisterFamilyScreen extends StatefulWidget {
  const RegisterFamilyScreen({super.key});

  @override
  State<RegisterFamilyScreen> createState() => _RegisterFamilyScreenState();
}

class _Claimant {
  final name = TextEditingController();
  String? relationship; // one of familyRelationships
}

class _RegisterFamilyScreenState extends State<RegisterFamilyScreen> {
  final _form = GlobalKey<FormState>();
  final _first = TextEditingController();
  final _family = TextEditingController();
  final _phone = TextEditingController();
  final _members = TextEditingController();
  final _idNumber = TextEditingController();
  final _care = CareCounts();
  final _claimants = <_Claimant>[];

  List<Map> _barangays = const [];
  List<Map> _sitios = const [];
  List<Map> _reports = const [];
  int? _barangayId, _sitioId, _reportId;
  UploadedFile? _idPhoto;
  bool _consent = false;
  bool _tried = false;
  bool _busy = false;
  bool _loadingReports = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _loadPlaces();
  }

  @override
  void dispose() {
    _care.dispose();
    super.dispose();
  }

  Future<void> _loadPlaces() async {
    final r = await api.lookupsResult();
    if (!mounted || !r.ok || r.json is! Map) return;
    final m = r.json as Map;
    setState(() {
      _barangays = ((m['barangays'] as List?) ?? const []).cast<Map>();
      _sitios = ((m['sitios'] as List?) ?? const []).cast<Map>();
    });
  }

  Future<void> _pickBarangay(int? id) async {
    setState(() {
      _barangayId = id;
      _sitioId = null;
      _reportId = null;
      _reports = const [];
      _loadingReports = id != null;
    });
    if (id == null) return;
    final r = await api.get('/public/beneficiaries/reports', query: {'barangay_id': '$id'});
    if (!mounted || _barangayId != id) return;
    setState(() {
      _loadingReports = false;
      _reports = r.ok && r.json is List ? (r.json as List).cast<Map>() : const [];
      if (_reports.length == 1) _reportId = asInt(_reports.first['report_id']);
    });
  }

  /// The sitio list follows the chosen barangay (cleared in _pickBarangay).
  List<Map> get _sitiosHere => sitiosOf(_sitios, _barangayId);

  Future<void> _submit() async {
    setState(() {
      _tried = true;
      _error = null;
    });
    final ok = _form.currentState!.validate();
    if (!ok || _idPhoto == null || !_consent || _reportId == null) {
      setState(() => _error = 'Please fill in the parts marked in red.');
      return;
    }
    setState(() => _busy = true);
    final r = await api.post('/public/beneficiaries', body: {
      'first_name': _first.text.trim(),
      'family_name': _family.text.trim(),
      'barangay_id': _barangayId,
      'sitio_id': _sitioId,
      'report_id': _reportId,
      'phone': _phone.text.trim(),
      'member_count': int.parse(_members.text.trim()),
      ..._care.body(),
      if (_idNumber.text.trim().isNotEmpty) 'id_number': _idNumber.text.trim(),
      'id_photo': {'file_id': _idPhoto!.fileId, 'claim_token': _idPhoto!.claimToken},
      'claimants': [
        for (final c in _claimants)
          if (c.name.text.trim().isNotEmpty)
            {'full_name': c.name.text.trim(), 'relationship': c.relationship},
      ],
      'consent': true,
    });
    if (!mounted) return;
    setState(() => _busy = false);
    if (!r.ok) {
      setState(() => _error = r.status == 0 ? 'No internet. Please try again.' : r.errorText);
      return;
    }
    await Navigator.of(context).pushReplacement(MaterialPageRoute(
      builder: (_) => FamilyRegisteredScreen(result: Map<String, dynamic>.from(r.json as Map)),
    ));
  }

  String? _required(String? v) => (v ?? '').trim().isEmpty ? 'Required' : null;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final sitios = _sitiosHere;
    return Scaffold(
      appBar: AppBar(title: const Text('Register your family')),
      body: Form(
        key: _form,
        child: ListView(
          padding: Space.page,
          children: [
            Text('One registration per family, for one disaster.', style: t.bodyLarge),
            Text('Your barangay checks it before the goods are given out.',
                style: t.bodyMedium),
            Gaps.v16,
            Text('Family head', style: t.titleMedium),
            Gaps.v8,
            AppTextField(
              controller: _first,
              label: 'First name',
              textCapitalization: TextCapitalization.words,
              validator: _required,
            ),
            Gaps.v12,
            AppTextField(
              controller: _family,
              label: 'Family name',
              textCapitalization: TextCapitalization.words,
              validator: _required,
            ),
            Gaps.v12,
            AppTextField(
              key: const Key('family-phone'),
              controller: _phone,
              label: 'Phone number',
              hint: '09171234567',
              keyboardType: TextInputType.phone,
              // 09XXXXXXXXX: digits only, 11 at most (core/shared).
              maxLength: 11,
              inputFormatters: phoneFormatters,
              validator: Validators.phMobile,
            ),
            Gaps.v12,
            AppTextField(
              controller: _members,
              key: const Key('family-members'),
              label: 'How many people in your family?',
              helper: 'Count everyone living with you, including you (1 to $maxFamilyMembers).',
              keyboardType: TextInputType.number,
              inputFormatters: familySizeFormatters,
              validator: familySizeRule,
              onChanged: (_) => setState(() {}),
            ),
            Gaps.v16,
            CareCountsFields(
              counts: _care,
              members: _members,
              title: 'Does anyone in your family need extra care? (optional)',
            ),
            Gaps.v24,
            Text('Where you live', style: t.titleMedium),
            Gaps.v8,
            DropdownButtonFormField<int>(
              key: const Key('family-barangay'),
              initialValue: _barangayId,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Barangay'),
              items: [
                for (final b in _barangays)
                  DropdownMenuItem(value: asInt(b['id']), child: Text('${b['name']}')),
              ],
              onChanged: _pickBarangay,
              validator: (v) => v == null ? 'Choose your barangay' : null,
            ),
            Gaps.v12,
            if (sitios.isNotEmpty) ...[
              DropdownButtonFormField<int>(
                key: ValueKey('family-sitio-$_barangayId'),
                initialValue: _sitioId,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Sitio'),
                items: [
                  for (final s in sitios)
                    DropdownMenuItem(value: asInt(s['id']), child: Text('${s['name']}')),
                ],
                onChanged: (v) => setState(() => _sitioId = v),
                validator: (v) => v == null ? 'Choose your sitio' : null,
              ),
              Gaps.v12,
            ],
            if (_barangayId != null) ...[
              if (_loadingReports)
                const LinearProgressIndicator()
              else if (_reports.isEmpty)
                const NoteBox.warning(
                  'There is no open disaster list for this barangay right now. '
                  'Ask your barangay.',
                )
              else
                DropdownButtonFormField<int>(
                  key: ValueKey('family-report-$_barangayId'),
                  initialValue: _reportId,
                  isExpanded: true,
                  decoration: const InputDecoration(labelText: 'Disaster'),
                  items: [
                    for (final r in _reports)
                      DropdownMenuItem(
                        value: asInt(r['report_id']),
                        child: Text('${r['label']}', overflow: TextOverflow.ellipsis),
                      ),
                  ],
                  onChanged: (v) => setState(() => _reportId = v),
                  validator: (v) => v == null ? 'Choose the disaster' : null,
                ),
            ],
            Gaps.v24,
            Text('Valid ID of the family head', style: t.titleMedium),
            Gaps.v8,
            UploadField(
              label: 'Photo of a valid ID',
              purpose: 'beneficiary_id',
              allowPdf: false,
              helperText: 'Any government ID, barangay ID or school ID.',
              errorText: _tried && _idPhoto == null ? 'Required' : null,
              onChanged: (f) => setState(() => _idPhoto = f),
            ),
            Gaps.v12,
            AppTextField(
              key: const Key('family-id-number'),
              controller: _idNumber,
              label: 'ID number (optional)',
              helper: 'As printed on the ID. We keep only a scrambled copy, to stop double registration.',
              maxLength: 40,
              validator: idNumberRule,
            ),
            Gaps.v24,
            Text('Others who may get the goods for you (optional)', style: t.titleMedium),
            Text('For example your husband, wife or eldest child.', style: t.bodySmall),
            for (final (i, c) in _claimants.indexed) ...[
              Gaps.v8,
              Row(
                children: [
                  Expanded(
                    flex: 3,
                    child: AppTextField(
                      controller: c.name,
                      label: 'Full name',
                      textCapitalization: TextCapitalization.words,
                      // A picked relationship needs a name to go with it.
                      validator: (v) => (v ?? '').trim().isEmpty && c.relationship != null
                          ? 'Required'
                          : null,
                    ),
                  ),
                  Gaps.h8,
                  Expanded(
                    flex: 2,
                    child: DropdownButtonFormField<String>(
                      // Keyed by the person, not the row number: removing a
                      // row above must not shift the picked values.
                      key: ObjectKey(c),
                      initialValue: c.relationship,
                      isExpanded: true,
                      decoration: const InputDecoration(labelText: 'Relationship'),
                      items: [
                        for (final r in familyRelationships)
                          DropdownMenuItem(value: r, child: Text(r, overflow: TextOverflow.ellipsis)),
                      ],
                      onChanged: (v) => setState(() => c.relationship = v),
                      validator: (v) => v == null && c.name.text.trim().isNotEmpty
                          ? 'Choose one'
                          : null,
                    ),
                  ),
                  IconButton(
                    tooltip: 'Remove',
                    onPressed: () => setState(() => _claimants.removeAt(i)),
                    icon: const Icon(Icons.close),
                  ),
                ],
              ),
            ],
            if (_claimants.length < 10)
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton.icon(
                  onPressed: () => setState(() => _claimants.add(_Claimant())),
                  icon: const Icon(Icons.person_add_alt),
                  label: const Text('Add a person'),
                ),
              ),
            Gaps.v16,
            AppCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('Data privacy', style: t.titleSmall),
                  Gaps.v4,
                  Text(familyPrivacyNotice, style: t.bodySmall),
                  CheckboxListTile(
                    key: const Key('family-consent'),
                    contentPadding: EdgeInsets.zero,
                    value: _consent,
                    onChanged: (v) => setState(() => _consent = v ?? false),
                    title: const Text('I agree'),
                    subtitle: _tried && !_consent
                        ? Text('Required', style: TextStyle(color: Theme.of(context).colorScheme.error))
                        : null,
                    controlAffinity: ListTileControlAffinity.leading,
                  ),
                ],
              ),
            ),
            if (_error != null) ...[Gaps.v12, NoteBox.danger(_error!)],
            Gaps.v16,
            AppButton(
              'Register my family',
              icon: Icons.how_to_reg,
              expand: true,
              large: true,
              loading: _busy,
              onPressed: _submit,
            ),
            Gaps.v32,
          ],
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// After registering: the reference number and QR
// ---------------------------------------------------------------------------
class FamilyRegisteredScreen extends StatelessWidget {
  final Map<String, dynamic> result;
  const FamilyRegisteredScreen({super.key, required this.result});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final ref = '${result['reference_no']}';
    return Scaffold(
      appBar: AppBar(title: const Text('Family registered')),
      body: ListView(
        padding: Space.page,
        children: [
          const Icon(Icons.check_circle, color: AppColors.success, size: 56),
          Gaps.v8,
          Text('Your family is registered.', textAlign: TextAlign.center, style: t.titleLarge),
          Gaps.v4,
          Text('Your barangay will check it before the goods are given out.',
              textAlign: TextAlign.center),
          Gaps.v16,
          FamilyQrCard(reference: ref, qrBase64: result['qr_image_base64'] as String?),
          Gaps.v16,
          const NoteBox(
            'Keep your reference number. With it and your phone number you can '
            'check your relief status here anytime.',
          ),
          Gaps.v16,
          AppButton(
            'Check my relief status',
            icon: Icons.search,
            expand: true,
            variant: AppButtonVariant.secondary,
            onPressed: () => Navigator.of(context).pushReplacement(
              MaterialPageRoute(builder: (_) => CheckStatusScreen(reference: ref)),
            ),
          ),
        ],
      ),
    );
  }
}

/// The family's QR code, reference number and "Save as image".
class FamilyQrCard extends StatelessWidget {
  final String reference;
  final String? qrBase64;
  const FamilyQrCard({super.key, required this.reference, this.qrBase64});

  @override
  Widget build(BuildContext context) {
    return AppCard(
      child: Column(
        children: [
          if (qrBase64 != null)
            Image.memory(
              base64Decode(qrBase64!),
              width: 200,
              height: 200,
              filterQuality: FilterQuality.none,
              gaplessPlayback: true,
            ),
          Gaps.v8,
          ReferenceText(reference),
          Gaps.v4,
          const Text(_qrInstruction, textAlign: TextAlign.center),
          Gaps.v12,
          SaveQrButton(
            qrBase64: qrBase64,
            reference: reference,
            subtitle: _qrSubtitle,
            instruction: _qrInstruction,
            label: 'Save as image',
            dialogTitle: 'Save your family QR',
          ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Check my relief status
// ---------------------------------------------------------------------------
class CheckStatusScreen extends StatefulWidget {
  final String? reference;
  const CheckStatusScreen({super.key, this.reference});

  @override
  State<CheckStatusScreen> createState() => _CheckStatusScreenState();
}

class _CheckStatusScreenState extends State<CheckStatusScreen> {
  final _form = GlobalKey<FormState>();
  late final _reference = TextEditingController(text: widget.reference ?? '');
  final _secret = TextEditingController();
  bool _usePin = false;
  bool _busy = false;
  String? _error;
  Map<String, dynamic>? _status;

  Map<String, dynamic> get _proof => {
    'reference_no': _reference.text.trim(),
    if (_usePin) 'pin': _secret.text.trim() else 'phone': _secret.text.trim(),
  };

  /// The QR holds only the reference number: scanning fills that box, and
  /// the family still types its phone or PIN (a QR seen or photographed at
  /// the barangay must not open the family's record by itself).
  Future<void> _scan() async {
    final raw = await scanMyFamilyQr(context);
    if (raw == null || !mounted) return;
    final ref = familyReference(raw);
    setState(() {
      if (ref == null) {
        _error = notMyFamilyQr(raw);
      } else {
        _reference.text = ref;
        _error = null;
      }
    });
  }

  Future<void> _check() async {
    // The form is gone once the status shows (a reload after "Report a
    // problem" re-sends the same proof).
    final form = _form.currentState;
    if (form != null && !form.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    final r = await api.post('/public/beneficiaries/status', body: _proof);
    if (!mounted) return;
    setState(() {
      _busy = false;
      if (r.ok && r.json is Map) {
        _status = Map<String, dynamic>.from(r.json as Map);
      } else {
        _error = r.status == 0 ? 'No internet. Please try again.' : r.errorText;
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final status = _status;
    return Scaffold(
      appBar: AppBar(title: const Text('My relief status')),
      body: status != null
          ? FamilyStatusView(
              status: status,
              proof: _proof,
              usedPin: _usePin,
              onReload: _check,
            )
          : Form(
              key: _form,
              child: ListView(
                padding: Space.page,
                children: [
                  const Text(
                    'Scan your family QR or type your reference number. '
                    'Then type the phone number you registered with.',
                  ),
                  Gaps.v16,
                  AppButton(
                    'Scan my family QR',
                    key: const Key('status-scan-qr'),
                    icon: Icons.qr_code_scanner,
                    variant: AppButtonVariant.secondary,
                    expand: true,
                    large: true,
                    onPressed: _scan,
                  ),
                  Gaps.v12,
                  AppTextField(
                    controller: _reference,
                    label: 'Reference number',
                    hint: 'BEN-2026-000123',
                    textCapitalization: TextCapitalization.characters,
                    validator: (v) => (v ?? '').trim().isEmpty ? 'Required' : null,
                  ),
                  Gaps.v12,
                  AppTextField(
                    key: ValueKey(_usePin ? 'status-pin' : 'status-phone'),
                    controller: _secret,
                    label: _usePin ? '6-digit PIN' : 'Phone number',
                    hint: _usePin ? null : '09171234567',
                    keyboardType: _usePin ? TextInputType.number : TextInputType.phone,
                    password: _usePin,
                    // Phone: 09XXXXXXXXX, 11 digits. PIN: 6 digits.
                    maxLength: _usePin ? 6 : 11,
                    inputFormatters: _usePin ? pinFormatters : phoneFormatters,
                    validator: _usePin ? pinRule : Validators.phMobile,
                  ),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: TextButton(
                      onPressed: () => setState(() {
                        _usePin = !_usePin;
                        _secret.clear();
                      }),
                      child: Text(_usePin
                          ? 'Use my phone number instead'
                          : 'No phone? Use the PIN from your barangay'),
                    ),
                  ),
                  if (_error != null) ...[Gaps.v8, NoteBox.danger(_error!)],
                  Gaps.v16,
                  AppButton(
                    'Check',
                    icon: Icons.search,
                    expand: true,
                    large: true,
                    loading: _busy,
                    onPressed: _check,
                  ),
                ],
              ),
            ),
    );
  }
}

/// What the family sees: status, QR, every release, and their complaints.
class FamilyStatusView extends StatelessWidget {
  final Map<String, dynamic> status;
  final Map<String, dynamic> proof;
  final bool usedPin;
  final Future<void> Function() onReload;

  const FamilyStatusView({
    super.key,
    required this.status,
    required this.proof,
    required this.usedPin,
    required this.onReload,
  });

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final releases = ((status['releases'] as List?) ?? const []).cast<Map>();
    final complaints = ((status['complaints'] as List?) ?? const []).cast<Map>();
    final st = status['status'] as String?;
    return RefreshIndicator(
      onRefresh: onReload,
      child: ListView(
        padding: Space.page,
        children: [
          AppCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(child: Text(familyStatusWords(st), style: t.titleLarge)),
                    StatusChip(st ?? ''),
                  ],
                ),
                Gaps.v4,
                Text('${status['report_label'] ?? ''} · ${status['barangay_name'] ?? ''}'),
                if (st == 'Rejected' && status['rejection_reason'] != null) ...[
                  Gaps.v8,
                  NoteBox.danger('Reason: ${status['rejection_reason']}'),
                ],
              ],
            ),
          ),
          Gaps.v16,
          FamilyQrCard(
            reference: '${status['reference_no']}',
            qrBase64: status['qr_image_base64'] as String?,
          ),
          if (usedPin) ...[
            Gaps.v12,
            const NoteBox(
              'Keep your PIN safe. We cannot show it again. If you lose it, '
              'ask your barangay to add your phone number.',
              icon: Icons.lock_outline,
            ),
          ],
          Gaps.v24,
          Text('Goods you received', style: t.titleMedium),
          Gaps.v8,
          if (releases.isEmpty)
            const Text('Nothing yet.')
          else
            for (final r in releases) _ReleaseCard(r),
          Gaps.v24,
          Text('Problems you reported', style: t.titleMedium),
          Gaps.v8,
          if (complaints.isEmpty) const Text('None.'),
          for (final c in complaints)
            AppCard(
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
                      '${c['release_no'] != null ? ' · about ${c['release_no']}' : ''}', style: t.bodySmall),
                  if (c['resolution_note'] != null) ...[
                    Gaps.v4,
                    Text('Answer from CSWS: ${c['resolution_note']}'),
                  ],
                ],
              ),
            ),
          Gaps.v16,
          AppButton(
            'Report a problem',
            icon: Icons.report_problem_outlined,
            variant: AppButtonVariant.secondary,
            expand: true,
            onPressed: () async {
              final sent = await reportProblem(context, proof,
                  releaseNos: [for (final r in releases) '${r['release_no']}']);
              if (sent) await onReload();
            },
          ),
          Gaps.v8,
          Text(
            'Problems go to the CSWS office only, not to the barangay.',
            textAlign: TextAlign.center,
            style: t.bodySmall,
          ),
          Gaps.v32,
        ],
      ),
    );
  }
}

class _ReleaseCard extends StatelessWidget {
  final Map r;
  const _ReleaseCard(this.r);

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final items = ((r['items'] as List?) ?? const []).cast<Map>();
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(niceDate(r['released_at']), style: t.titleSmall),
          for (final i in items) Text('• ${itemLine(i)}'),
          Gaps.v4,
          Text('Received by ${r['receiver_name']}', style: t.bodySmall),
          Text('Recorded by ${r['recorded_by'] ?? 'the barangay'} · ${r['release_no']}',
              style: t.bodySmall),
        ],
      ),
    );
  }
}

/// The complaint types, exactly as the backend accepts them.
const complaintTypes = [
  'Not received',
  'Wrong quantity',
  'Claimed by someone else',
  'Other',
];

/// Choice in "Which release?" for a problem not about one release.
const notAboutARelease = 'Not about one release';

/// "Report a problem": returns true when it was sent. [releaseNos]: the
/// family's releases; picking one links the problem to it.
Future<bool> reportProblem(BuildContext context, Map<String, dynamic> proof,
    {List<String> releaseNos = const []}) async {
  final v = await formDialog(
    context,
    title: 'Report a problem',
    message: 'This goes to the CSWS office only.',
    confirm: 'Send',
    fields: [
      const DialogField('type', 'What happened?', options: complaintTypes),
      if (releaseNos.isNotEmpty)
        DialogField('release', 'Which release?', required: false, initial: notAboutARelease,
            options: [notAboutARelease, ...releaseNos]),
      const DialogField('note', 'Tell us more (needed for "Other")', required: false, multiline: true),
    ],
  );
  if (v == null || !context.mounted) return false;
  final r = await act(
    context,
    () => api.post('/public/beneficiaries/complaints', body: {
      ...proof,
      'complaint_type': v['type'],
      if ((v['release'] ?? '').isNotEmpty && v['release'] != notAboutARelease) 'release_no': v['release'],
      if ((v['note'] ?? '').isNotEmpty) 'note': v['note'],
    }),
    success: 'Sent. CSWS will look into it. You will see the answer here.',
  );
  return r.ok;
}
