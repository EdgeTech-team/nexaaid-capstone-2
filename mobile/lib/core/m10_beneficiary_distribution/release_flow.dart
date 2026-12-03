// Module 10: giving goods to one family, one screen per step.
//
//   1 Find       scan the family QR (CSWS receiving's scanner), type the
//                BEN- number, or search a name (and sitio)
//   2 Check      Verified -> go on; Pending -> the rep ticks the two checks
//                (ID seen, lives here) to verify now; Rejected -> blocked
//                with the reason; possible duplicate -> blocked until
//                resolved; already received goods today -> "Give again"
//                needs a reason (once a day per family)
//   3 Receiver   the family head, an allowed claimant, or another person
//                (name + relationship)
//   4 Items      this family's pack (the bigger one for a big family),
//                editable, never more than what is left
//   5 Sign       the receiver signs (signature_pad.dart); a photo of the
//                receiver is needed for "someone else" and for giving again
//   6 Done       the release number (RL-2026-000512)
//
// The server checks everything again; a 409 "already received" from it
// opens the same "Give again" dialog. Each save carries a client_ref, so
// saving again after a lost answer never records the goods twice.
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../m8_delivery_tracking/signature_pad.dart';
import '../shared/api.dart' show ApiResult;
import '../shared/input_formatters.dart' show phoneFormatters;
import '../shared/upload_field.dart';
import '../shared/widgets.dart';
import 'family_common.dart';
import 'family_scan.dart';

Future<void> openReleaseFlow(BuildContext context, Map distribution, {Map? household, bool scan = false}) =>
    Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => ReleaseFlowScreen(distribution: distribution, household: household, autoScan: scan),
    ));

const releaseSteps = ['Find', 'Check', 'Receiver', 'Items', 'Sign', 'Done'];

class ReleaseFlowScreen extends StatefulWidget {
  final Map distribution;

  /// Start at "Check" with this household (e.g. right after a walk-in).
  final Map? household;

  /// Open the camera at once ("Scan family QR" on the distribution screen),
  /// like CSWS Receive's scan button.
  final bool autoScan;

  const ReleaseFlowScreen({super.key, required this.distribution, this.household, this.autoScan = false});

  @override
  State<ReleaseFlowScreen> createState() => _ReleaseFlowScreenState();
}

class _ReleaseFlowScreenState extends State<ReleaseFlowScreen> {
  late int _step = widget.household == null ? 0 : 1;
  late Map? _h = widget.household;
  bool _checkId = false, _checkHere = false;
  bool get _verifyNow => _checkId && _checkHere;
  String _receiver = 'Head';
  int? _claimantId;
  final _otherName = TextEditingController();
  final _otherRelationship = TextEditingController();
  late final Map<int, TextEditingController> _qty = _initialQty();
  final _signature = SignatureController();
  UploadedFile? _photo;
  String? _signatureFileId;
  String? _againReason;
  String? _clientRef; // one per release; kept when saving again after a lost answer
  bool _busy = false;
  String? _error;
  Map? _done;

  // Find
  final _search = TextEditingController();
  List<Map>? _found;
  String? _lookedUp; // the BEN- reference of the last scan / typed reference

  @override
  void initState() {
    super.initState();
    if (widget.autoScan && widget.household == null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _scan();
      });
    }
  }

  int get _distId => asInt(widget.distribution['distribution_id']);
  List<Map> get _stock => (widget.distribution['stock'] as List).cast<Map>();

  Map<int, TextEditingController> _initialQty() {
    final rows = (widget.household?['pack'] as List?) ?? (widget.distribution['pack'] as List?) ?? const [];
    final pack = {for (final p in rows.cast<Map>()) asInt(p['item_id']): asInt(p['quantity'])};
    return {
      for (final s in _stock) asInt(s['item_id']): TextEditingController(text: pack[asInt(s['item_id'])]?.toString() ?? ''),
    };
  }

  // -------------------------------------------------------------- step 1
  Future<void> _find({String? ref, String? q}) async {
    setState(() {
      _busy = true;
      _error = null;
      _lookedUp = ref;
    });
    final r = await api.get('/distributions/$_distId/find', query: {
      'ref': ?ref,
      'q': ?q,
    });
    if (!mounted) return;
    setState(() {
      _busy = false;
      if (r.ok) {
        _found = (r.json as List).cast<Map>();
        if (ref != null && _found!.length == 1) _pick(_found!.first);
      } else {
        _error = r.errorText;
      }
    });
  }

  /// The shared camera scanner (as CSWS Receive). A code that is not a
  /// family QR is refused here, before asking the server.
  Future<void> _scan() async {
    final raw = await scanFamilyQr(context);
    if (raw == null || !mounted) return;
    final ref = familyReference(raw);
    if (ref == null) {
      setState(() {
        _found = null;
        _error = notAFamilyQr(raw);
      });
      return;
    }
    _search.text = ref;
    await _find(ref: ref);
  }

  /// The search box: a BEN- reference (any case, spaces) or a name.
  void _searchTyped() {
    final s = _search.text.trim();
    if (s.isEmpty) return;
    final ref = familyReference(s);
    ref != null ? _find(ref: ref) : _find(q: s);
  }

  void _pick(Map h) {
    setState(() {
      _h = h;
      _step = 1;
      _checkId = false;
      _checkHere = false;
      _againReason = null;
      _clientRef = null;
      _receiver = 'Head';
      _claimantId = null;
      _fillPack(h);
    });
  }

  /// This family's pack from the server (the bigger one for a big family),
  /// or the distribution's pack.
  void _fillPack(Map? h) {
    final rows = (h?['pack'] as List?) ?? (widget.distribution['pack'] as List?) ?? const [];
    final pack = {for (final p in rows.cast<Map>()) asInt(p['item_id']): asInt(p['quantity'])};
    for (final e in _qty.entries) {
      e.value.text = pack[e.key]?.toString() ?? '';
    }
  }

  /// A photo of the receiver: needed for "someone else" and when giving again.
  bool get _photoNeeded => _receiver == 'Other' || _againReason != null;

  // -------------------------------------------------------------- step 2
  Future<void> _continueFromCheck() async {
    final h = _h!;
    if (h['already_received'] != null && _againReason == null) {
      final reason = await askGiveAgain(context, h['already_received'] as Map);
      if (reason == null) return;
      _againReason = reason;
    }
    setState(() => _step = 2);
  }

  // -------------------------------------------------------------- submit
  Map<String, int> _items() => {
    for (final e in _qty.entries)
      if ((int.tryParse(e.value.text) ?? 0) > 0) '${e.key}': int.parse(e.value.text),
  };

  String? _itemsProblem() {
    final items = _items();
    if (items.isEmpty) return 'Give at least one item.';
    for (final s in _stock) {
      final want = items['${asInt(s['item_id'])}'] ?? 0;
      if (want > asInt(s['balance'])) {
        return 'Only ${s['balance']} ${s['unit'] ?? ''} of ${s['item_name']} left.';
      }
    }
    return null;
  }

  Future<void> _submit() async {
    if (_signature.isEmpty) {
      setState(() => _error = 'The receiver must sign in the box.');
      return;
    }
    if (_photoNeeded && _photo == null) {
      setState(() => _error = _againReason != null
          ? 'Take a photo of the person receiving. It is needed when giving again.'
          : 'Take a photo of the person receiving. It is needed when someone else receives.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    if (_signatureFileId == null) {
      final png = await _signature.drawing.toPng();
      if (png == null) {
        setState(() {
          _busy = false;
          _error = 'The receiver must sign in the box.';
        });
        return;
      }
      final up = await api.upload(purpose: 'release_signature', bytes: png, filename: 'signature.png');
      if (!up.ok) {
        setState(() {
          _busy = false;
          _error = up.errorText;
        });
        return;
      }
      _signatureFileId = (up.json as Map)['file_id'] as String;
    }
    final r = await _send();
    if (!mounted) return;
    if (r.status == 409 && r.json is Map && (r.json as Map)['detail'] is Map) {
      // Someone else gave this family goods today meanwhile: same
      // "Give again" dialog; giving again needs the receiver's photo.
      final detail = (r.json as Map)['detail'] as Map;
      setState(() => _busy = false);
      final reason = await askGiveAgain(context, detail['already_received'] as Map);
      if (reason == null || !mounted) return;
      _againReason = reason;
      if (_photo == null) {
        setState(() => _error = 'Take a photo of the person receiving. It is needed when giving again.');
        return;
      }
      setState(() => _busy = true);
      final again = await _send();
      if (!mounted) return;
      _finish(again);
      return;
    }
    _finish(r);
  }

  Future<ApiResult> _send() => api.post('/distributions/$_distId/releases', body: {
    'client_ref': _clientRef ??= newClientRef(),
    'household_id': asInt(_h!['household_id']),
    'receiver_type': _receiver,
    if (_receiver == 'Claimant') 'claimant_id': _claimantId,
    if (_receiver == 'Other') ...{
      'receiver_name': _otherName.text.trim(),
      'receiver_relationship': _otherRelationship.text.trim(),
    },
    'items': [
      for (final e in _items().entries) {'item_id': int.parse(e.key), 'quantity': e.value},
    ],
    'signature_file_id': _signatureFileId,
    if (_photo != null) 'photo_file_id': _photo!.fileId,
    if (_againReason != null) 'override_reason': _againReason,
    'verify_now': _verifyNow,
    if (_verifyNow) ...verifyChecksBody(),
  });

  void _finish(ApiResult r) {
    setState(() {
      _busy = false;
      if (r.ok) {
        _done = r.json as Map;
        _step = 5;
      } else {
        // The same client_ref goes again: saving twice never records twice.
        _error = r.status == 0
            ? 'Cannot reach the server. Tap "Save release" again when the signal is back. '
                'It will not be recorded twice.'
            : r.errorText;
      }
    });
  }

  void _next() {
    setState(() {
      _found = null;
      _lookedUp = null;
      _error = null;
      _search.clear();
      _h = null;
      _done = null;
      _signature.clear();
      _signatureFileId = null;
      _photo = null;
      _againReason = null;
      _clientRef = null;
      _step = 0;
      _fillPack(null);
    });
  }

  // -------------------------------------------------------------- build
  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text('Give goods · ${releaseSteps[_step]}')),
      body: Column(
        children: [
          LinearProgressIndicator(value: (_step + 1) / releaseSteps.length),
          Expanded(
            child: ListView(
              padding: Space.page,
              children: [
                ...switch (_step) {
                  0 => _findStep(),
                  1 => _checkStep(),
                  2 => _receiverStep(),
                  3 => _itemsStep(),
                  4 => _signStep(),
                  _ => _doneStep(),
                },
                if (_error != null) ...[Gaps.v12, NoteBox.danger(_error!)],
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _backNext({required VoidCallback? onNext, String next = 'Next', VoidCallback? onBack}) => Padding(
    padding: const EdgeInsets.only(top: Space.lg),
    child: Row(
      children: [
        if (onBack != null)
          Expanded(child: AppButton('Back', variant: AppButtonVariant.secondary, onPressed: onBack)),
        if (onBack != null) Gaps.h12,
        Expanded(child: AppButton(next, onPressed: onNext, loading: _busy)),
      ],
    ),
  );

  List<Widget> _findStep() {
    final t = Theme.of(context).textTheme;
    return [
      AppButton('Scan family QR', icon: Icons.qr_code_scanner, expand: true, large: true, onPressed: _scan),
      Gaps.v16,
      Text('Or type the BEN- number or a name', style: t.titleSmall),
      Gaps.v8,
      TextField(
        key: const Key('release-search'),
        controller: _search,
        textInputAction: TextInputAction.search,
        decoration: const InputDecoration(prefixIcon: Icon(Icons.search), hintText: 'BEN-2026-000123 or Dela Cruz'),
        onSubmitted: (_) => _searchTyped(),
      ),
      Gaps.v8,
      AppButton('Search', icon: Icons.search, variant: AppButtonVariant.secondary, loading: _busy,
          onPressed: _searchTyped),
      if (_found != null) ...[
        Gaps.v16,
        if (_found!.isEmpty)
          NoteBox.warning(_lookedUp != null
              ? '$_lookedUp is not on this distribution\'s list (another disaster or barangay). '
                  'If the family lives here, register them as a walk-in family.'
              : 'Not registered for this disaster. Register them as a walk-in family.'),
        for (final h in _found!)
          AppCard(
            onTap: () => _pick(h),
            child: Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(familyName(h), style: t.titleSmall),
                      Text('${h['reference_no']} · ${h['sitio_name'] ?? ''}', style: t.bodySmall),
                      ExtraCareTag(h),
                      if (h['already_received'] != null)
                        const Text('Already received goods today', style: TextStyle(color: warningColor)),
                    ],
                  ),
                ),
                StatusChip('${h['status']}'),
              ],
            ),
          ),
      ],
    ];
  }

  List<Widget> _checkStep() {
    final t = Theme.of(context).textTheme;
    final h = _h!;
    final status = h['status'];
    final flagged = h['flagged'] == true;
    final received = h['already_received'] as Map?;
    final blocked = status == 'Rejected' || flagged;
    return [
      Text(familyName(h), style: t.headlineSmall),
      Text('${h['reference_no']} · ${h['member_count']} people · ${h['sitio_name'] ?? ''}'),
      ExtraCareTag(h),
      if (_bigFamily(h))
        Text('Big family: the bigger pack is filled in.', style: t.bodySmall),
      Gaps.v12,
      if (status == 'Verified' && !flagged && received == null)
        const NoteBox('Checked. You can give the goods.', icon: Icons.verified, color: AppColors.success),
      if (status == 'Rejected') NoteBox.danger('Not accepted: ${h['rejection_reason'] ?? h['block_reason']}'),
      if (flagged)
        const NoteBox.danger('Possible duplicate. Resolve it in Beneficiaries first (merge or "not a duplicate").'),
      if (status == 'Pending' && !flagged) ...[
        const NoteBox.warning('Not checked yet. Check both, then you can give the goods.'),
        CheckboxListTile(
          key: const Key('verify-identity'),
          value: _checkId,
          onChanged: (v) => setState(() => _checkId = v ?? false),
          title: const Text(verifyCheckIdentity),
          controlAffinity: ListTileControlAffinity.leading,
        ),
        CheckboxListTile(
          key: const Key('verify-lives-here'),
          value: _checkHere,
          onChanged: (v) => setState(() => _checkHere = v ?? false),
          title: const Text(verifyCheckLivesHere),
          controlAffinity: ListTileControlAffinity.leading,
        ),
      ],
      if (received != null) ...[
        Gaps.v8,
        NoteBox.warning(
          'Already received goods today: ${received['release_no']}, '
          '${niceDate(received['released_at'])}, to ${received['receiver_name']} '
          '(recorded by ${received['released_by'] ?? 'the barangay'}). '
          'One release per family a day. To give again, you need a reason.',
        ),
        if (_againReason != null) Text('Reason for giving again: $_againReason'),
      ],
      _backNext(
        onBack: () => setState(() => _step = 0),
        onNext: blocked || (status == 'Pending' && !_verifyNow) ? null : _continueFromCheck,
      ),
    ];
  }

  bool _bigFamily(Map h) {
    final from = widget.distribution['large_family_from'];
    return from != null && asInt(h['member_count']) >= asInt(from);
  }

  List<Widget> _receiverStep() {
    final h = _h!;
    final claimants = ((h['claimants'] as List?) ?? const []).cast<Map>();
    final ok = _receiver == 'Head' ||
        (_receiver == 'Claimant' && _claimantId != null) ||
        (_receiver == 'Other' && _otherName.text.trim().length > 1 && _otherRelationship.text.trim().length > 1);
    return [
      const Text('Who is receiving?'),
      RadioGroup<String>(
        groupValue: _receiver == 'Claimant' ? 'Claimant:$_claimantId' : _receiver,
        onChanged: (v) => setState(() {
          if (v == null) return;
          if (v.startsWith('Claimant:')) {
            _receiver = 'Claimant';
            _claimantId = int.parse(v.split(':')[1]);
          } else {
            _receiver = v;
          }
        }),
        child: Column(
          children: [
            RadioListTile<String>(value: 'Head', title: Text('${familyName(h)} (family head)')),
            for (final c in claimants)
              RadioListTile<String>(
                value: 'Claimant:${c['claimant_id']}',
                title: Text('${c['full_name']} (${c['relationship']})'),
              ),
            const RadioListTile<String>(value: 'Other', title: Text('Someone else')),
          ],
        ),
      ),
      if (_receiver == 'Other') ...[
        AppTextField(controller: _otherName, label: 'Their full name', onChanged: (_) => setState(() {})),
        Gaps.v8,
        AppTextField(controller: _otherRelationship, label: 'Relationship to the family head',
            onChanged: (_) => setState(() {})),
      ],
      _backNext(onBack: () => setState(() => _step = 1), onNext: ok ? () => setState(() => _step = 3) : null),
    ];
  }

  List<Widget> _itemsStep() {
    final problem = _itemsProblem();
    return [
      const Text('What does this family get? The family pack is filled in.'),
      Gaps.v8,
      for (final s in _stock)
        Padding(
          padding: const EdgeInsets.only(bottom: Space.sm),
          child: TextField(
            key: Key('qty-${s['item_id']}'),
            controller: _qty[asInt(s['item_id'])],
            keyboardType: TextInputType.number,
            inputFormatters: [FilteringTextInputFormatter.digitsOnly],
            onChanged: (_) => setState(() {}),
            decoration: InputDecoration(
              labelText: '${s['item_name']} (${s['unit'] ?? ''})',
              helperText: '${s['balance']} left',
            ),
          ),
        ),
      if (problem != null) Text(problem, style: const TextStyle(color: AppColors.danger)),
      _backNext(onBack: () => setState(() => _step = 2), onNext: problem == null ? () => setState(() => _step = 4) : null),
    ];
  }

  List<Widget> _signStep() {
    final t = Theme.of(context).textTheme;
    final who = _receiver == 'Head'
        ? familyName(_h!)
        : _receiver == 'Other'
        ? _otherName.text.trim()
        : 'the claimant';
    return [
      Text('Signature of $who', style: t.titleSmall),
      Gaps.v4,
      SignaturePad(key: const Key('release-signature'), controller: _signature),
      Align(
        alignment: Alignment.centerRight,
        child: TextButton(onPressed: () {
          _signature.clear();
          _signatureFileId = null;
          setState(() {});
        }, child: const Text('Clear')),
      ),
      UploadField(
        key: const Key('release-photo'),
        label: _photoNeeded ? 'Photo of the person receiving (needed)' : 'Photo of the handover (optional)',
        purpose: 'release_photo',
        allowPdf: false,
        helperText: _photoNeeded
            ? (_againReason != null
                ? 'Needed because this family already received goods today.'
                : 'Needed because someone other than the family receives.')
            : null,
        onChanged: (f) => setState(() => _photo = f),
      ),
      _backNext(onBack: () => setState(() => _step = 3), next: 'Save release', onNext: _submit),
    ];
  }

  List<Widget> _doneStep() {
    final t = Theme.of(context).textTheme;
    final d = _done!;
    return [
      const Icon(Icons.check_circle, color: AppColors.success, size: 56),
      Gaps.v8,
      Text('Goods given', textAlign: TextAlign.center, style: t.titleLarge),
      Gaps.v8,
      ReferenceText('${d['release_no']}'),
      Gaps.v8,
      Text('${familyName(_h!)} · ${[for (final i in (d['items'] as List).cast<Map>()) itemLine(i)].join(', ')}',
          textAlign: TextAlign.center),
      Gaps.v24,
      AppButton('Scan next family', icon: Icons.qr_code_scanner, expand: true, large: true, onPressed: () {
        _next();
        _scan();
      }),
      Gaps.v8,
      AppButton('Find next family by name', icon: Icons.search, variant: AppButtonVariant.secondary,
          expand: true, onPressed: _next),
      Gaps.v8,
      AppButton('Back to the distribution', variant: AppButtonVariant.secondary, expand: true,
          onPressed: () => Navigator.of(context).pop()),
    ];
  }
}

/// "Already received goods today": returns the reason for giving again, or
/// null. Sent as override_reason; the receiver's photo is then needed too.
Future<String?> askGiveAgain(BuildContext context, Map received) async {
  final v = await formDialog(
    context,
    title: 'This family already received goods today',
    message: '${received['release_no']} on ${niceDate(received['released_at'])}, '
        'to ${received['receiver_name']} (recorded by ${received['released_by'] ?? 'the barangay'}). '
        'Give again only with a reason. You will also take a photo of the person receiving.',
    confirm: 'Give again',
    dismiss: 'Do not give',
    fields: const [
      DialogField('reason', 'Reason for giving again', hint: 'e.g. Family of 12, approved by the captain'),
    ],
  );
  final reason = v?['reason']?.trim();
  return reason == null || reason.isEmpty ? null : reason;
}

// ---------------------------------------------------------------------------
// Walk-in registration at the distribution
// ---------------------------------------------------------------------------
Future<void> openWalkIn(BuildContext context, Map distribution) => Navigator.of(context)
    .push(MaterialPageRoute(builder: (_) => WalkInScreen(distribution: distribution)));

class WalkInScreen extends StatefulWidget {
  final Map distribution;
  const WalkInScreen({super.key, required this.distribution});

  @override
  State<WalkInScreen> createState() => _WalkInScreenState();
}

class _WalkInScreenState extends State<WalkInScreen> {
  final _form = GlobalKey<FormState>();
  final _first = TextEditingController();
  final _family = TextEditingController();
  final _phone = TextEditingController();
  final _members = TextEditingController();
  final _idNumber = TextEditingController();
  final _noIdReason = TextEditingController();
  final _care = CareCounts();
  List<Map> _sitios = const [];
  int? _sitioId;
  UploadedFile? _id;
  bool _consent = false;
  bool _checkId = false, _checkHere = false;
  // One per walk-in: a save repeated after a lost answer returns the family
  // already saved (with a new PIN) instead of registering it twice.
  final String _clientRef = newClientRef();
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    api.lookupsResult().then((r) {
      if (!mounted || !r.ok) return;
      final b = asInt(widget.distribution['barangay_id']);
      setState(() => _sitios = sitiosOf((((r.json as Map)['sitios'] as List?) ?? const []).cast<Map>(), b));
    });
  }

  @override
  void dispose() {
    _care.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    final problem = !_consent
        ? 'The family must agree to the privacy notice.'
        : !(_checkId && _checkHere)
        ? 'Tick both checks before registering the family.'
        : null;
    if (problem != null) {
      setState(() => _error = problem);
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    final r = await api.post('/distributions/${widget.distribution['distribution_id']}/walk-in', body: {
      'first_name': _first.text.trim(),
      'family_name': _family.text.trim(),
      'sitio_id': _sitioId,
      if (_phone.text.trim().isNotEmpty) 'phone': _phone.text.trim(),
      'member_count': int.parse(_members.text.trim()),
      ..._care.body(),
      if (_idNumber.text.trim().isNotEmpty) 'id_number': _idNumber.text.trim(),
      if (_id != null) 'id_photo': {'file_id': _id!.fileId} else 'no_id_reason': _noIdReason.text.trim(),
      'claimants': [],
      'consent': true,
      ...verifyChecksBody(),
      'client_ref': _clientRef,
    });
    if (!mounted) return;
    setState(() => _busy = false);
    if (!r.ok) {
      setState(() => _error = r.status == 0
          ? 'Cannot reach the server. Tap "Register and continue" again when the signal is back. '
              'The family will not be registered twice.'
          : r.errorText);
      return;
    }
    final out = r.json as Map;
    final h = out['household'] as Map;
    final pin = out['lookup_pin'] as String?;
    if (pin != null) await showPinOnce(context, '${h['reference_no']}', pin);
    if (!mounted) return;
    if (h['status'] == 'Verified') {
      final dist = await api.get('/distributions/${widget.distribution['distribution_id']}');
      final find = await api.get('/distributions/${widget.distribution['distribution_id']}/find',
          query: {'ref': '${h['reference_no']}'});
      if (!mounted) return;
      final row = find.ok && (find.json as List).isNotEmpty ? (find.json as List).first as Map : h;
      await Navigator.of(context).pushReplacement(MaterialPageRoute(
        builder: (_) => ReleaseFlowScreen(distribution: dist.ok ? dist.json as Map : widget.distribution, household: row),
      ));
    } else {
      AppToast.show(context, '${out['message']}');
      Navigator.of(context).pop();
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Walk-in family')),
      body: Form(
        key: _form,
        child: ListView(
          padding: Space.page,
          children: [
            const Text('For a family not on the list. You check them now; CSWS sees every walk-in '
                'in the distribution report.'),
            Gaps.v12,
            AppTextField(controller: _first, label: 'First name',
                validator: (v) => (v ?? '').trim().isEmpty ? 'Required' : null),
            Gaps.v8,
            AppTextField(controller: _family, label: 'Family name',
                validator: (v) => (v ?? '').trim().isEmpty ? 'Required' : null),
            Gaps.v8,
            // The barangay is the distribution's (the rep's own): shown as a
            // dropdown with that one barangay, never typed.
            DropdownButtonFormField<int>(
              key: const Key('walk-in-barangay'),
              initialValue: asInt(widget.distribution['barangay_id']),
              decoration: const InputDecoration(labelText: 'Barangay'),
              items: [
                DropdownMenuItem(
                  value: asInt(widget.distribution['barangay_id']),
                  child: Text('${widget.distribution['barangay_name'] ?? 'Your barangay'}'),
                ),
              ],
              onChanged: null,
            ),
            Gaps.v8,
            if (_sitios.isNotEmpty) ...[
              DropdownButtonFormField<int>(
                key: const Key('walk-in-sitio'),
                initialValue: _sitioId,
                decoration: const InputDecoration(labelText: 'Sitio'),
                items: [for (final s in _sitios) DropdownMenuItem(value: asInt(s['id']), child: Text('${s['name']}'))],
                onChanged: (v) => setState(() => _sitioId = v),
                validator: (v) => v == null ? 'Choose the sitio' : null,
              ),
              Gaps.v8,
            ],
            AppTextField(
              key: const Key('walk-in-phone'),
              controller: _phone,
              label: 'Phone number (optional)',
              hint: '09171234567',
              keyboardType: TextInputType.phone,
              maxLength: 11,
              inputFormatters: phoneFormatters,
              validator: optionalPhoneRule,
              helper: 'No phone? They get a 6-digit PIN to check their status.',
            ),
            Gaps.v8,
            AppTextField(
              key: const Key('walk-in-members'),
              controller: _members,
              label: 'People in the family',
              keyboardType: TextInputType.number,
              inputFormatters: familySizeFormatters,
              validator: familySizeRule,
              onChanged: (_) => setState(() {}),
            ),
            Gaps.v12,
            CareCountsFields(counts: _care, members: _members),
            Gaps.v12,
            UploadField(
              label: 'Photo of their ID',
              purpose: 'beneficiary_id',
              allowPdf: false,
              helperText: 'No ID? Leave this empty and write why below.',
              onChanged: (f) => setState(() => _id = f),
            ),
            if (_id == null) ...[
              Gaps.v8,
              AppTextField(
                key: const Key('walk-in-no-id-reason'),
                controller: _noIdReason,
                label: 'Why is there no ID?',
                hint: 'e.g. ID lost in the flood',
                validator: (v) => _id == null && (v ?? '').trim().length < 3
                    ? 'Take a photo of their ID, or write why there is none'
                    : null,
              ),
            ],
            Gaps.v8,
            AppTextField(
              key: const Key('walk-in-id-number'),
              controller: _idNumber,
              label: 'ID number (optional)',
              helper: 'Helps catch the same person registering twice.',
              maxLength: 40,
              validator: idNumberRule,
            ),
            Gaps.v12,
            Text('You checked', style: Theme.of(context).textTheme.titleSmall),
            CheckboxListTile(
              key: const Key('verify-identity'),
              value: _checkId,
              onChanged: (v) => setState(() => _checkId = v ?? false),
              title: const Text(verifyCheckIdentity),
              controlAffinity: ListTileControlAffinity.leading,
            ),
            CheckboxListTile(
              key: const Key('verify-lives-here'),
              value: _checkHere,
              onChanged: (v) => setState(() => _checkHere = v ?? false),
              title: const Text(verifyCheckLivesHere),
              controlAffinity: ListTileControlAffinity.leading,
            ),
            Gaps.v12,
            Text(familyPrivacyNotice, style: Theme.of(context).textTheme.bodySmall),
            CheckboxListTile(
              value: _consent,
              onChanged: (v) => setState(() => _consent = v ?? false),
              title: const Text('I read this to the family and they agree.'),
              controlAffinity: ListTileControlAffinity.leading,
            ),
            if (_error != null) NoteBox.danger(_error!),
            Gaps.v12,
            AppButton('Register and continue', icon: Icons.how_to_reg, expand: true, large: true,
                loading: _busy, onPressed: _save),
          ],
        ),
      ),
    );
  }
}

/// Shows a walk-in's lookup PIN once. It is never shown again.
Future<void> showPinOnce(BuildContext context, String reference, String pin) => showDialog<void>(
  context: context,
  barrierDismissible: false,
  builder: (ctx) => AlertDialog(
    title: const Text('Give this PIN to the family'),
    content: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        const Text('With their reference number it lets them check their relief status.'),
        Gaps.v12,
        ReferenceText(reference),
        Gaps.v8,
        Text(pin, style: Theme.of(ctx).textTheme.displaySmall?.copyWith(letterSpacing: 6)),
        Gaps.v12,
        const NoteBox.warning('Write it down for them now. It will not be shown again.'),
      ],
    ),
    actions: [
      FilledButton(onPressed: () => Navigator.pop(ctx), child: const Text('I gave the PIN')),
    ],
  ),
);
