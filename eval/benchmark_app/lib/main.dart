import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';

const String defaultBridgeUrl = 'http://127.0.0.1:8099';
const List<String> kDistances = <String>['0.3m', '1.0m', '1.8m'];

typedef BridgeGetFn = Future<Map<String, dynamic>> Function(String path);
typedef BridgePostFn =
    Future<Map<String, dynamic>> Function(
      String path, [
      Map<String, dynamic>? body,
    ]);
typedef ExitFn = Never Function(int code);

void main() {
  runApp(const BenchmarkApp());
}

class BenchmarkApp extends StatelessWidget {
  const BenchmarkApp({
    super.key,
    this.bridgeUrl = defaultBridgeUrl,
    this.enablePolling = true,
    this.getFn,
    this.postFn,
    this.exitFn,
    this.initialState,
  });

  final String bridgeUrl;
  final bool enablePolling;
  final BridgeGetFn? getFn;
  final BridgePostFn? postFn;
  final ExitFn? exitFn;
  final Map<String, dynamic>? initialState;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'SecureLink Live Audio Benchmark',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        useMaterial3: true,
        brightness: Brightness.dark,
        colorSchemeSeed: Colors.teal,
      ),
      home: BenchmarkHomePage(
        bridgeUrl: bridgeUrl,
        enablePolling: enablePolling,
        getFn: getFn,
        postFn: postFn,
        exitFn: exitFn,
        initialState: initialState,
      ),
    );
  }
}

class BenchmarkHomePage extends StatefulWidget {
  const BenchmarkHomePage({
    super.key,
    this.bridgeUrl = defaultBridgeUrl,
    this.enablePolling = true,
    this.getFn,
    this.postFn,
    this.exitFn,
    this.initialState,
  });

  final String bridgeUrl;
  final bool enablePolling;
  final BridgeGetFn? getFn;
  final BridgePostFn? postFn;
  final ExitFn? exitFn;
  final Map<String, dynamic>? initialState;

  @override
  State<BenchmarkHomePage> createState() => _BenchmarkHomePageState();
}

class _BenchmarkHomePageState extends State<BenchmarkHomePage> {
  HttpClient? _http;

  Timer? _pollTimer;
  bool _pollInFlight = false;
  bool _actionInFlight = false;
  bool _bridgeConnected = false;
  String? _errorBanner;
  Map<String, dynamic> _state = <String, dynamic>{};

  @override
  void initState() {
    super.initState();
    if (widget.initialState != null) {
      _state = Map<String, dynamic>.from(widget.initialState!);
      _bridgeConnected = true;
    }
    if (widget.enablePolling) {
      unawaited(_fetchState());
      _pollTimer = Timer.periodic(
        const Duration(milliseconds: 300),
        (_) => unawaited(_fetchState()),
      );
    }
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _http?.close(force: true);
    super.dispose();
  }

  HttpClient _ensureHttp() {
    return _http ??= (HttpClient()
      ..connectionTimeout = const Duration(seconds: 3));
  }

  Future<Map<String, dynamic>> _defaultGet(String path) async {
    final uri = Uri.parse('${widget.bridgeUrl}$path');
    final req = await _ensureHttp().getUrl(uri);
    final res = await req.close();
    final raw = await utf8.decoder.bind(res).join();
    final decoded = jsonDecode(raw) as Map<String, dynamic>;
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw HttpException(decoded['detail']?.toString() ?? 'HTTP ${res.statusCode}');
    }
    return decoded;
  }

  Future<Map<String, dynamic>> _defaultPost(
    String path, [
    Map<String, dynamic>? body,
  ]) async {
    final uri = Uri.parse('${widget.bridgeUrl}$path');
    final req = await _ensureHttp().postUrl(uri);
    req.headers.contentType = ContentType.json;
    if (body != null) {
      req.write(jsonEncode(body));
    }
    final res = await req.close();
    final raw = await utf8.decoder.bind(res).join();
    final decoded = jsonDecode(raw) as Map<String, dynamic>;
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw HttpException(decoded['detail']?.toString() ?? 'HTTP ${res.statusCode}');
    }
    return decoded;
  }

  Future<void> _fetchState() async {
    if (_pollInFlight || !mounted) {
      return;
    }
    _pollInFlight = true;
    try {
      final getter = widget.getFn ?? _defaultGet;
      final data = await getter('/state');
      if (!mounted) {
        return;
      }
      setState(() {
        _state = data;
        _bridgeConnected = true;
        _errorBanner = null;
      });
    } catch (e) {
      if (!mounted) {
        return;
      }
      setState(() {
        _bridgeConnected = false;
        _errorBanner = 'Waiting for Python bridge at ${widget.bridgeUrl} ($e)';
      });
    } finally {
      _pollInFlight = false;
    }
  }

  Future<void> _sendAction(
    String path, {
    Map<String, dynamic>? body,
    bool exitAfter = false,
  }) async {
    if (_actionInFlight) {
      return;
    }
    setState(() {
      _actionInFlight = true;
      _errorBanner = null;
    });
    try {
      final poster = widget.postFn ?? _defaultPost;
      final resp = await poster(path, body);
      if (exitAfter) {
        _pollTimer?.cancel();
        (widget.exitFn ?? exit)(0);
      }
      if (!mounted) {
        return;
      }
      setState(() {
        _state = resp;
        _bridgeConnected = true;
      });
    } catch (e) {
      if (!mounted) {
        return;
      }
      setState(() {
        _errorBanner = e.toString();
      });
    } finally {
      if (mounted) {
        setState(() {
          _actionInFlight = false;
        });
      }
    }
  }

  String _statusBadgeLabel(String status) {
    if (!_bridgeConnected) {
      return 'BRIDGE OFFLINE';
    }
    switch (status) {
      case 'ARMED':
        return 'ARMED — SPEAK NOW';
      case 'PROCESSING':
        return 'PROCESSING...';
      case 'READY_FOR_REVIEW':
        return 'READY';
      case 'INTERRUPTED':
        return 'USB INTERRUPTED';
      case 'DONE':
        return 'DONE';
      default:
        return 'IDLE';
    }
  }

  Color _statusBadgeColor(String status) {
    if (!_bridgeConnected) {
      return Colors.grey.shade700;
    }
    switch (status) {
      case 'ARMED':
        return Colors.green.shade700;
      case 'PROCESSING':
        return Colors.blue.shade700;
      case 'READY_FOR_REVIEW':
        return Colors.teal.shade700;
      case 'INTERRUPTED':
        return Colors.red.shade700;
      case 'DONE':
        return Colors.indigo.shade700;
      default:
        return Colors.blueGrey.shade700;
    }
  }

  Color _expectedLevelColor(String level) {
    switch (level) {
      case 'DANGER':
        return Colors.red.shade700;
      case 'THREAT':
        return Colors.deepOrange.shade700;
      case 'WARNING':
        return Colors.amber.shade800;
      default:
        return Colors.green.shade800;
    }
  }

  @override
  Widget build(BuildContext context) {
    final status = _state['status']?.toString() ?? 'IDLE';
    final distance = _state['distance']?.toString() ?? '0.3m';
    final noise = _state['noise_condition']?.toString() ?? 'fan_on';
    final totalTrials = (_state['total_trials'] as num?)?.toInt() ?? 20;
    final completedCount = (_state['completed_count'] as num?)?.toInt() ?? 0;
    final currentTrial = _state['current_trial'] as Map<String, dynamic>?;
    final trialId = currentTrial?['trial_id']?.toString() ?? 'DONE';
    final language = currentTrial?['language']?.toString() ?? '-';
    final expectedLevel = currentTrial?['expected_level']?.toString() ?? '-';
    final referenceText =
        currentTrial?['reference_text']?.toString() ??
        'All 20 sentences for $distance are recorded.';
    final interruptionReason = _state['interruption_reason']?.toString();
    final usbConnected = _state['usb_connected'] == true;
    final usbDeviceId = _state['usb_device_id']?.toString() ?? 'No Pin';
    final usbPort = _state['usb_port']?.toString() ?? '--';

    final lastResult = _state['last_result'] as Map<String, dynamic>?;
    final counters =
        (_state['counters'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final logs = ((_state['recent_logs'] as List<dynamic>?) ?? const <dynamic>[])
        .map((e) => e.toString())
        .toList();

    final canArm =
        _bridgeConnected &&
        !_actionInFlight &&
        (status == 'IDLE' || status == 'INTERRUPTED');
    final canRestart =
        _bridgeConnected &&
        !_actionInFlight &&
        (status == 'ARMED' ||
            status == 'READY_FOR_REVIEW' ||
            status == 'INTERRUPTED');
    final canAccept =
        _bridgeConnected && !_actionInFlight && status == 'READY_FOR_REVIEW';
    final canSaveAndQuit = _bridgeConnected && !_actionInFlight;

    final badgeColor = _statusBadgeColor(status);
    final badgeLabel = _statusBadgeLabel(status);

    final werVal = lastResult?['wer'] as num?;
    final werPct = werVal != null
        ? '${(werVal.toDouble() * 100.0).toStringAsFixed(1)}%'
        : '--';
    final asrText = lastResult?['asr_transcript']?.toString() ?? '--';
    final asrStatus = lastResult?['asr_status']?.toString() ?? '--';
    final predLevel = lastResult?['predicted_level']?.toString() ?? '--';
    final predScore = lastResult?['predicted_score']?.toString() ?? '--';
    final totalMs = lastResult?['total_ms']?.toString() ?? '--';
    final durS = lastResult?['duration_s']?.toString() ?? '--';

    return Scaffold(
      appBar: AppBar(
        title: const Text('SecureLink Live-Audio Benchmark'),
        toolbarHeight: 48,
        actions: [
          Center(
            child: Padding(
              padding: const EdgeInsets.only(right: 16),
              child: Text(
                usbConnected
                    ? 'USB: $usbDeviceId ($usbPort) | noise=$noise'
                    : 'USB: Disconnected | noise=$noise',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ),
          ),
        ],
      ),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            // 1. Header Row
            Wrap(
              spacing: 12,
              runSpacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              alignment: WrapAlignment.spaceBetween,
              children: [
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Text('Distance: '),
                    const SizedBox(width: 6),
                    DropdownButton<String>(
                      value: kDistances.contains(distance)
                          ? distance
                          : kDistances.first,
                      onChanged: _bridgeConnected && !_actionInFlight
                          ? (val) {
                              if (val != null) {
                                unawaited(
                                  _sendAction(
                                    '/config',
                                    body: <String, dynamic>{
                                      'distance': val,
                                      'noise_condition': noise,
                                    },
                                  ),
                                );
                              }
                            }
                          : null,
                      items: kDistances
                          .map(
                            (d) => DropdownMenuItem<String>(
                              value: d,
                              child: Text(d),
                            ),
                          )
                          .toList(),
                    ),
                    const SizedBox(width: 20),
                    Text(
                      '$trialId / $totalTrials  (Done: $completedCount/$totalTrials)',
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 14,
                    vertical: 8,
                  ),
                  decoration: BoxDecoration(
                    color: badgeColor,
                    borderRadius: BorderRadius.circular(6),
                  ),
                  child: Text(
                    badgeLabel,
                    style: const TextStyle(
                      color: Colors.white,
                      fontWeight: FontWeight.bold,
                      letterSpacing: 0.6,
                    ),
                  ),
                ),
              ],
            ),
            if (_errorBanner != null) ...[
              const SizedBox(height: 8),
              Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(
                  color: Colors.red.shade900.withAlpha(120),
                  borderRadius: BorderRadius.circular(6),
                ),
                child: Text(
                  _errorBanner!,
                  style: const TextStyle(color: Colors.white, fontSize: 12),
                ),
              ),
            ],
            if (status == 'INTERRUPTED') ...[
              const SizedBox(height: 8),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: Colors.red.shade800,
                  borderRadius: BorderRadius.circular(6),
                ),
                child: Text(
                  'USB stream interrupted (${interruptionReason ?? "re-handshake"}). '
                  'Click "Arm / Record" or "Restart Recording" to retry this trial.',
                  style: const TextStyle(
                    color: Colors.white,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
            ],
            const SizedBox(height: 12),

            // 2. Script Box
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Text(
                          'SCRIPT TO READ ($trialId)',
                          style: Theme.of(context).textTheme.labelLarge,
                        ),
                        const SizedBox(width: 12),
                        Chip(
                          label: Text('lang: $language'),
                          visualDensity: VisualDensity.compact,
                        ),
                        const SizedBox(width: 8),
                        Chip(
                          backgroundColor: _expectedLevelColor(expectedLevel),
                          label: Text(
                            'expected: $expectedLevel',
                            style: const TextStyle(color: Colors.white),
                          ),
                          visualDensity: VisualDensity.compact,
                        ),
                      ],
                    ),
                    const SizedBox(height: 12),
                    SelectableText(
                      '"$referenceText"',
                      style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                        fontWeight: FontWeight.w600,
                        height: 1.35,
                      ),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 12),

            // 3. Action Button Row
            Wrap(
              spacing: 10,
              runSpacing: 8,
              children: [
                ElevatedButton.icon(
                  onPressed: canArm ? () => _sendAction('/arm') : null,
                  icon: const Icon(Icons.mic),
                  label: const Text('Arm / Record'),
                ),
                OutlinedButton.icon(
                  onPressed: canRestart ? () => _sendAction('/restart') : null,
                  icon: const Icon(Icons.refresh),
                  label: const Text('Restart Recording'),
                ),
                FilledButton.icon(
                  onPressed: canAccept ? () => _sendAction('/accept') : null,
                  icon: const Icon(Icons.check),
                  label: const Text('Accept & Next'),
                ),
                const SizedBox(width: 16),
                FilledButton.tonalIcon(
                  onPressed: canSaveAndQuit
                      ? () => _sendAction('/save_and_quit', exitAfter: true)
                      : null,
                  icon: const Icon(Icons.save_alt),
                  label: const Text('Save & Quit'),
                ),
              ],
            ),
            const SizedBox(height: 12),

            // 4. Plain Scrollable Log Panel
            Expanded(
              child: Card(
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: ListView(
                    children: [
                      Text(
                        'LATEST CAPTURE & RUN LOG',
                        style: Theme.of(context).textTheme.labelLarge,
                      ),
                      const SizedBox(height: 8),
                      Container(
                        width: double.infinity,
                        padding: const EdgeInsets.all(10),
                        decoration: BoxDecoration(
                          color: Colors.black26,
                          borderRadius: BorderRadius.circular(6),
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              'ASR Text: "$asrText"   (Status: $asrStatus, Dur: ${durS}s)',
                              style: const TextStyle(
                                fontFamily: 'monospace',
                                fontSize: 13,
                              ),
                            ),
                            const SizedBox(height: 4),
                            Text(
                              'WER: $werPct   |   Predicted: $predLevel ($predScore)   |   Total: $totalMs ms',
                              style: const TextStyle(
                                fontFamily: 'monospace',
                                fontSize: 13,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                            const SizedBox(height: 4),
                            Text(
                              'Counters: USB Complete=${counters['usb_complete_count'] ?? 0} | '
                              'Interrupted=${counters['interrupted_usb_streams'] ?? 0} | '
                              'Retries(trial)=${counters['retries_current_trial'] ?? 0} | '
                              'Missed VAD(done)=${counters['missed_vad_attempts_total'] ?? 0}',
                              style: Theme.of(context).textTheme.bodySmall
                                  ?.copyWith(fontFamily: 'monospace'),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 8),
                      const Divider(height: 1),
                      const SizedBox(height: 8),
                      if (logs.isEmpty)
                        const Text(
                          'No benchmark events yet.',
                          style: TextStyle(fontFamily: 'monospace'),
                        )
                      else
                        for (final line in logs.reversed)
                          Padding(
                            padding: const EdgeInsets.symmetric(vertical: 2),
                            child: Text(
                              line,
                              style: const TextStyle(
                                fontFamily: 'monospace',
                                fontSize: 12,
                              ),
                            ),
                          ),
                    ],
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
