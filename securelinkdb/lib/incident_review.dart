import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

const _reviewMint = Color(0xFF61D9AA);
const _reviewInk = Color(0xFFECF8F2);
const _reviewSurface = Color(0xFF10251F);
const _reviewField = Color(0xFF132E26);
const _reviewBorder = Color(0xFF31584B);

ButtonStyle incidentReviewActionStyle({bool emphasized = false}) {
  return OutlinedButton.styleFrom(
    foregroundColor: emphasized ? _reviewMint : _reviewInk,
    backgroundColor: emphasized ? const Color(0xFF173C30) : _reviewSurface,
    side: const BorderSide(color: _reviewBorder),
    padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 10),
    minimumSize: const Size(0, 40),
    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(11)),
    textStyle: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
  );
}

ThemeData _incidentReviewTheme(BuildContext context) {
  final theme = Theme.of(context);
  final fieldShape = OutlineInputBorder(
    borderRadius: BorderRadius.circular(11),
    borderSide: const BorderSide(color: _reviewBorder),
  );
  return theme.copyWith(
    colorScheme: theme.colorScheme.copyWith(
      primary: _reviewMint,
      onPrimary: const Color(0xFF08231A),
      surface: _reviewSurface,
      onSurface: _reviewInk,
      outline: _reviewBorder,
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: _reviewField,
      border: fieldShape,
      enabledBorder: fieldShape,
      focusedBorder: fieldShape.copyWith(
        borderSide: const BorderSide(color: _reviewMint, width: 1.4),
      ),
      labelStyle: const TextStyle(color: Color(0xFFBCD8CD)),
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
    ),
    chipTheme: theme.chipTheme.copyWith(
      backgroundColor: _reviewField,
      selectedColor: const Color(0xFF23604B),
      labelStyle: const TextStyle(color: _reviewInk),
      side: const BorderSide(color: _reviewBorder),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(style: incidentReviewActionStyle()),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: _reviewMint,
        foregroundColor: const Color(0xFF08231A),
        minimumSize: const Size(0, 42),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(11)),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(
        foregroundColor: const Color(0xFFBCD8CD),
        minimumSize: const Size(0, 42),
      ),
    ),
  );
}

class _ReviewDialogHeading extends StatelessWidget {
  const _ReviewDialogHeading({required this.icon, required this.title});

  final IconData icon;
  final String title;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        DecoratedBox(
          decoration: BoxDecoration(
            color: _reviewField,
            border: Border.all(color: _reviewBorder),
            borderRadius: BorderRadius.circular(11),
          ),
          child: Padding(
            padding: const EdgeInsets.all(9),
            child: Icon(icon, color: _reviewMint, size: 19),
          ),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Text(
            title,
            style: const TextStyle(color: _reviewInk, fontSize: 19, fontWeight: FontWeight.w700),
          ),
        ),
      ],
    );
  }
}

ShapeBorder _reviewDialogShape() => RoundedRectangleBorder(
  borderRadius: BorderRadius.circular(20),
  side: const BorderSide(color: _reviewBorder),
);

Future<Uint8List> _post(
  List<String> path,
  Map<String, Object?> body, {
  String? authorityKey,
}) async {
  final client = HttpClient()..connectionTimeout = const Duration(seconds: 4);
  try {
    final uri = Uri(
      scheme: 'http',
      host: '127.0.0.1',
      port: 8080,
      pathSegments: path,
    );
    final request = await client.postUrl(uri);
    request.followRedirects = false;
    request.headers.contentType = ContentType.json;
    if (authorityKey != null) {
      request.headers.set('x-evidence-authority', authorityKey);
    }
    request.write(jsonEncode(body));
    final response = await request.close().timeout(const Duration(seconds: 45));
    final bytes = await consolidateHttpClientResponseBytes(
      response,
    ).timeout(const Duration(seconds: 10));
    if (response.statusCode != HttpStatus.ok) {
      String? detail;
      try {
        final data = jsonDecode(utf8.decode(bytes));
        if (data is Map && data['detail'] is String) {
          detail = data['detail'] as String;
        }
      } on FormatException {
        // Use a generic message when the backend does not return JSON.
      }
      throw _ReviewError(
        detail ?? 'Request failed (HTTP ${response.statusCode}).',
      );
    }
    return bytes;
  } finally {
    client.close(force: true);
  }
}

class _ReviewError implements Exception {
  const _ReviewError(this.message);
  final String message;
}

mixin _ReviewRequest<T extends StatefulWidget> on State<T> {
  bool busy = false;
  String? error;

  Future<void> submit(Future<void> Function() action) async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await action();
    } on _ReviewError catch (e) {
      if (mounted) setState(() => error = e.message);
    } catch (_) {
      if (mounted) {
        setState(
          () => error =
              'The request could not be completed. Check the local backend and try again.',
        );
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }
}

Future<void> showTrainingFeedback(
  BuildContext context, {
  String? incidentId,
  String transcript = '',
}) async {
  final saved = await showDialog<bool>(
    context: context,
    builder: (dialogContext) => Theme(
      data: _incidentReviewTheme(dialogContext),
      child: _TrainingDialog(incidentId: incidentId, transcript: transcript),
    ),
  );
  if (saved == true && context.mounted) {
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Saved to the training dataset.')),
    );
  }
}

class _TrainingDialog extends StatefulWidget {
  const _TrainingDialog({required this.incidentId, required this.transcript});
  final String? incidentId;
  final String transcript;

  @override
  State<_TrainingDialog> createState() => _TrainingDialogState();
}

class _TrainingDialogState extends State<_TrainingDialog>
    with _ReviewRequest<_TrainingDialog> {
  final _term = TextEditingController();
  final _sample = TextEditingController();
  int? _label;
  int? _selectedWord;
  bool _approved = false;
  bool _addContext = false;

  @override
  void dispose() {
    _term.dispose();
    _sample.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final terms = RegExp(
      r"\p{L}+(?:[-'’]\p{L}+)*",
      unicode: true,
    ).allMatches(widget.transcript).map((match) => match.group(0)!).toList();
    return AlertDialog(
      backgroundColor: _reviewSurface,
      surfaceTintColor: Colors.transparent,
      shape: _reviewDialogShape(),
      title: _ReviewDialogHeading(
        icon: Icons.edit_note_rounded,
        title: widget.incidentId == null ? 'Add training word' : 'Mark training word',
      ),
      content: SizedBox(
        width: 500,
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (terms.isNotEmpty) ...[
                const Text(
                  'Select a word from the transcript, then correct it below. Type a word if it was missed entirely.',
                ),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 6,
                  children: [
                    for (final (index, word) in terms.indexed)
                      ChoiceChip(
                        label: Text(word),
                        selected: _selectedWord == index,
                        onSelected: busy
                            ? null
                            : (selected) => setState(() {
                                _selectedWord = selected ? index : null;
                                _term.text = selected ? word : '';
                              }),
                      ),
                  ],
                ),
              ],
              TextField(
                controller: _term,
                enabled: !busy,
                maxLength: 48,
                decoration: const InputDecoration(
                  labelText: 'Correct word or phrase',
                ),
              ),
              CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text(
                  'Add a labeled sentence for context training',
                ),
                value: _addContext,
                onChanged: busy
                    ? null
                    : (value) => setState(() => _addContext = value!),
              ),
              if (_addContext) ...[
                TextField(
                  controller: _sample,
                  enabled: !busy,
                  maxLength: 320,
                  maxLines: 2,
                  decoration: const InputDecoration(
                    labelText: 'De-identified sentence containing the word',
                  ),
                ),
                DropdownButton<int>(
                  isExpanded: true,
                  dropdownColor: _reviewField,
                  value: _label,
                  hint: const Text('Choose the intended context'),
                  items: const [
                    DropdownMenuItem(
                      value: 0,
                      child: Text('Ordinary conversation'),
                    ),
                    DropdownMenuItem(
                      value: 1,
                      child: Text('Verbal harassment'),
                    ),
                    DropdownMenuItem(
                      value: 2,
                      child: Text('Extortion or demand'),
                    ),
                    DropdownMenuItem(value: 3, child: Text('Direct threat')),
                  ],
                  onChanged: busy
                      ? null
                      : (value) => setState(() => _label = value),
                ),
              ],
              CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text(
                  'I verified the wording and removed personal identifiers.',
                ),
                value: _approved,
                onChanged: busy
                    ? null
                    : (value) => setState(() => _approved = value!),
              ),
              if (error != null)
                Text(
                  error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: busy ? null : () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        FilledButton(
          onPressed: busy || !_approved || (_addContext && _label == null)
              ? null
              : () => submit(() async {
                  await _post(
                    ['api', 'training-feedback'],
                    {
                      'incident_id': widget.incidentId,
                      'term': _term.text,
                      'text': _addContext ? _sample.text : '',
                      'label': _addContext ? _label : null,
                      'approved': true,
                    },
                  );
                  if (context.mounted) Navigator.pop(context, true);
                }),
          child: Text(busy ? 'Saving…' : 'Add to dataset'),
        ),
      ],
    );
  }
}

Future<void> showInvestigationReview(
  BuildContext context, {
  required String incidentId,
  required String transcript,
  required bool audio,
  required bool snapshot,
}) {
  return showDialog<void>(
    context: context,
    builder: (dialogContext) => Theme(
      data: _incidentReviewTheme(dialogContext),
      child: _InvestigationDialog(
        incidentId: incidentId,
        transcript: transcript,
        audio: audio,
        snapshot: snapshot,
      ),
    ),
  );
}

class _InvestigationDialog extends StatefulWidget {
  const _InvestigationDialog({
    required this.incidentId,
    required this.transcript,
    required this.audio,
    required this.snapshot,
  });
  final String incidentId;
  final String transcript;
  final bool audio;
  final bool snapshot;

  @override
  State<_InvestigationDialog> createState() => _InvestigationDialogState();
}

class _InvestigationDialogState extends State<_InvestigationDialog>
    with _ReviewRequest<_InvestigationDialog> {
  final _key = TextEditingController();
  final _reference = TextEditingController();
  final _player = AudioPlayer();
  MemoryImage? _image;
  Map<String, dynamic>? _comparison;
  bool _approvedTransfer = false;

  @override
  void dispose() {
    _key.dispose();
    _reference.dispose();
    unawaited(_image?.evict());
    unawaited(_player.dispose());
    super.dispose();
  }

  void _open(String kind) => submit(() async {
    final comparison = kind == 'cloud';
    final bytes = await _post(
      [
        'api',
        'incidents',
        widget.incidentId,
        if (comparison) 'cloud-review' else ...['original-evidence', kind],
      ],
      {
        'reference': _reference.text.trim(),
        if (comparison) 'approved_transfer': _approvedTransfer,
      },
      authorityKey: _key.text,
    );
    if (!mounted) return;
    switch (kind) {
      case 'audio':
        await _player.play(BytesSource(bytes, mimeType: 'audio/wav'));
      case 'snapshot':
        unawaited(_image?.evict());
        setState(() => _image = MemoryImage(bytes));
      case 'cloud':
        setState(
          () => _comparison =
              jsonDecode(utf8.decode(bytes)) as Map<String, dynamic>,
        );
    }
  });

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      backgroundColor: _reviewSurface,
      surfaceTintColor: Colors.transparent,
      shape: _reviewDialogShape(),
      title: const _ReviewDialogHeading(
        icon: Icons.lock_outline_rounded,
        title: 'Request original evidence',
      ),
      content: SizedBox(
        width: 540,
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Opening or sending original evidence records the investigation reference.',
              ),
              TextField(
                controller: _reference,
                enabled: !busy,
                decoration: const InputDecoration(
                  labelText: 'Investigation reference',
                ),
              ),
              TextField(
                controller: _key,
                enabled: !busy,
                obscureText: true,
                autocorrect: false,
                enableSuggestions: false,
                decoration: const InputDecoration(labelText: 'Authority key'),
              ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                children: [
                  if (widget.audio) ...[
                    OutlinedButton(
                      onPressed: busy ? null : () => _open('audio'),
                      child: const Text('Play original audio'),
                    ),
                    TextButton(
                      onPressed: () => _player.stop(),
                      child: const Text('Stop audio'),
                    ),
                  ],
                  if (widget.snapshot)
                    OutlinedButton(
                      onPressed: busy ? null : () => _open('snapshot'),
                      child: const Text('View original snapshot'),
                    ),
                ],
              ),
              if (_image != null) Image(image: _image!, height: 240),
              if (widget.audio) ...[
                CheckboxListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text(
                    'I have approval to send this original audio to OpenAI for comparison.',
                  ),
                  value: _approvedTransfer,
                  onChanged: busy
                      ? null
                      : (value) => setState(() => _approvedTransfer = value!),
                ),
                OutlinedButton(
                  onPressed: !_approvedTransfer || busy
                      ? null
                      : () => _open('cloud'),
                  child: const Text('Compare with cloud AI'),
                ),
              ],
              if (busy) const LinearProgressIndicator(),
              if (error != null)
                Text(
                  error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              if (_comparison case final comparison?) ...[
                const SizedBox(height: 12),
                const Text(
                  'Local transcript',
                  style: TextStyle(fontWeight: FontWeight.bold),
                ),
                SelectableText(widget.transcript),
                const SizedBox(height: 8),
                const Text(
                  'Cloud transcript',
                  style: TextStyle(fontWeight: FontWeight.bold),
                ),
                SelectableText(comparison['transcript'] as String? ?? ''),
                const SizedBox(height: 8),
                const Text(
                  'Cloud context suggestion',
                  style: TextStyle(fontWeight: FontWeight.bold),
                ),
                SelectableText(
                  (comparison['context_note'] as String? ?? '').isEmpty
                      ? 'Context analysis is unavailable for this comparison.'
                      : comparison['context_note'] as String,
                ),
              ],
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Close'),
        ),
      ],
    );
  }
}
