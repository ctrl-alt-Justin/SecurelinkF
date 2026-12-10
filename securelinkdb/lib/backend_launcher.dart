import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/foundation.dart';

typedef ProcessStarter = Future<Process> Function(
  String executable,
  List<String> arguments, {
  String? workingDirectory,
  Map<String, String>? environment,
  ProcessStartMode mode,
});

typedef BackendProbe = Future<bool> Function();

/// Launch configuration resolved for starting `server.py` (or a bundled `server.exe`).
class BackendLaunchTarget {
  const BackendLaunchTarget({
    required this.executable,
    required this.arguments,
    required this.workingDirectory,
  });

  final String executable;
  final List<String> arguments;
  final String workingDirectory;
}

String _joinPath(String base, String child) {
  final sep = Platform.pathSeparator;
  final cleanedBase = base.endsWith('/') || base.endsWith('\\')
      ? base.substring(0, base.length - 1)
      : base;
  return '$cleanedBase$sep$child';
}

bool _isDirectoryLikePath(String path) => Directory(path).existsSync();

/// Walks [startDir] and up to [maxLevels] ancestors checking for `server.py`
/// directly or inside a `securelinkdb/` child directory.
String? _findServerDirFromAncestors(String startDir, {int maxLevels = 8}) {
  var current = Directory(startDir);
  for (int i = 0; i <= maxLevels; i++) {
    if (File(_joinPath(current.path, 'server.py')).existsSync()) {
      return current.path;
    }
    final nested = _joinPath(current.path, 'securelinkdb');
    if (File(_joinPath(nested, 'server.py')).existsSync()) {
      return nested;
    }
    final parent = current.parent;
    if (parent.path == current.path) {
      break;
    }
    current = parent;
  }
  return null;
}

/// Resolves the `securelinkdb/` directory containing `server.py` for both
/// `flutter run -d windows` (`cwd == securelinkdb/`) and the packaged Windows
/// Release runner (`build/windows/x64/runner/Release/`).
String? resolveServerDirectory({
  String? executablePath,
  String? currentDirectory,
}) {
  final exePath = executablePath ?? Platform.resolvedExecutable;
  final exeDir = _isDirectoryLikePath(exePath)
      ? exePath
      : File(exePath).parent.path;

  if (File(_joinPath(exeDir, 'server.py')).existsSync()) {
    return exeDir;
  }

  final cwd = currentDirectory ?? Directory.current.path;
  if (File(_joinPath(cwd, 'server.py')).existsSync()) {
    return cwd;
  }
  final cwdNested = _joinPath(cwd, 'securelinkdb');
  if (File(_joinPath(cwdNested, 'server.py')).existsSync()) {
    return cwdNested;
  }

  final fromExe = _findServerDirFromAncestors(exeDir, maxLevels: 8);
  if (fromExe != null) {
    return fromExe;
  }

  return _findServerDirFromAncestors(cwd, maxLevels: 6);
}

List<String> _defaultWhichLookup(String command, {bool? isWindows}) {
  final win = isWindows ?? Platform.isWindows;
  try {
    final res = Process.runSync(win ? 'where.exe' : 'which', [command]);
    if (res.exitCode != 0) return const [];
    return (res.stdout as String)
        .split(RegExp(r'\r?\n'))
        .map((s) => s.trim())
        .where((s) => s.isNotEmpty)
        .toList();
  } catch (_) {
    return const [];
  }
}

bool _isWindowsStoreStub(String path) =>
    path.toLowerCase().contains(r'\microsoft\windowsapps\');

/// Resolves the preferred Python executable and arguments for `server.py`.
/// Prefers a project/active virtual environment, then real `python` on PATH,
/// then `py -3` on Windows, before falling back to `'python'`.
(String, List<String>) resolvePythonCommand(
  String serverDir, {
  String? virtualEnv,
  List<String> Function(String command)? whichLookup,
  bool? isWindows,
}) {
  final win = isWindows ?? Platform.isWindows;
  final parentDir = Directory(serverDir).parent.path;
  final envVenv = virtualEnv ?? Platform.environment['VIRTUAL_ENV'];

  final venvRoots = <String>[
    if (envVenv != null && envVenv.trim().isNotEmpty) envVenv.trim(),
    _joinPath(serverDir, '.venv'),
    _joinPath(serverDir, 'venv'),
    _joinPath(parentDir, '.venv'),
    _joinPath(parentDir, 'venv'),
  ];

  for (final root in venvRoots) {
    final candidate = win
        ? _joinPath(_joinPath(root, 'Scripts'), 'python.exe')
        : _joinPath(_joinPath(root, 'bin'), 'python');
    if (File(candidate).existsSync()) {
      return (candidate, const ['server.py']);
    }
  }

  final lookup = whichLookup ?? ((cmd) => _defaultWhichLookup(cmd, isWindows: win));

  for (final cmd in win ? const ['python'] : const ['python3', 'python']) {
    for (final candidate in lookup(cmd)) {
      if (win && _isWindowsStoreStub(candidate)) {
        continue;
      }
      if (candidate.isNotEmpty) {
        return (candidate, const ['server.py']);
      }
    }
  }

  if (win) {
    for (final pyLauncher in lookup('py')) {
      if (_isWindowsStoreStub(pyLauncher)) {
        continue;
      }
      if (pyLauncher.isNotEmpty) {
        return (pyLauncher, const ['-3', 'server.py']);
      }
    }
  }

  return ('python', const ['server.py']);
}

/// Resolves executable, arguments, and working directory for launching the
/// local SecureLink backend.
BackendLaunchTarget? resolveBackendLaunchTarget({
  String? executablePath,
  String? currentDirectory,
  String? virtualEnv,
  List<String> Function(String command)? whichLookup,
  bool? isWindows,
}) {
  final exePath = executablePath ?? Platform.resolvedExecutable;
  final exeDir = _isDirectoryLikePath(exePath)
      ? exePath
      : File(exePath).parent.path;

  final bundledExe = _joinPath(exeDir, 'server.exe');
  if (File(bundledExe).existsSync()) {
    return BackendLaunchTarget(
      executable: bundledExe,
      arguments: const [],
      workingDirectory: exeDir,
    );
  }

  final serverDir = resolveServerDirectory(
    executablePath: exePath,
    currentDirectory: currentDirectory,
  );
  if (serverDir == null) {
    return null;
  }

  final (pythonExe, args) = resolvePythonCommand(
    serverDir,
    virtualEnv: virtualEnv,
    whichLookup: whichLookup,
    isWindows: isWindows,
  );
  return BackendLaunchTarget(
    executable: pythonExe,
    arguments: args,
    workingDirectory: serverDir,
  );
}

Future<Process> _defaultProcessStarter(
  String executable,
  List<String> arguments, {
  String? workingDirectory,
  Map<String, String>? environment,
  ProcessStartMode mode = ProcessStartMode.normal,
}) {
  return Process.start(
    executable,
    arguments,
    workingDirectory: workingDirectory,
    environment: environment,
    mode: mode,
  );
}

String _generateShutdownToken() {
  final rng = Random.secure();
  final bytes = List<int>.generate(24, (_) => rng.nextInt(256));
  return bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
}

/// Supervises the local Python AI backend (`securelinkdb/server.py`) on desktop.
class ServerManager {
  static Process? _ownedBackendProcess;
  static String? _ownedShutdownToken;

  static void authorizeLocalEnrollment(HttpClientRequest request) {
    final token = _ownedShutdownToken;
    if (token != null) request.headers.set('X-SecureLink-Desktop-Token', token);
  }
  static String _ownedHost = '127.0.0.1';
  static int _ownedPort = 8080;
  static Future<void>? _stoppingFuture;
  static bool _intentionalStop = false;

  static bool isStarting = false;
  static String statusMessage = 'Checking...';
  static Map<String, dynamic>? backendInfo;
  static bool hasUsbConnectRoute = false;
  static String? backendMismatchError;
  static int? lastUnexpectedExitCode;
  static String? lastUnexpectedExitMessage;

  static bool get hasOwnedBackendProcess => _ownedBackendProcess != null;

  /// Probes `GET http://host:port/api/usb/status` (with quick TCP fallback)
  /// within [timeout] (~500 ms) before deciding whether to spawn.
  static Future<bool> probeBackend({
    String host = '127.0.0.1',
    int port = 8080,
    Duration timeout = const Duration(milliseconds: 500),
  }) async {
    final client = HttpClient()..connectionTimeout = timeout;
    try {
      final req = await client
          .getUrl(Uri.parse('http://$host:$port/api/usb/status'))
          .timeout(timeout);
      final res = await req.close().timeout(timeout);
      await res.drain<void>();
      return res.statusCode == 200;
    } catch (_) {
      Socket? socket;
      try {
        socket = await Socket.connect(host, port, timeout: timeout);
        return true;
      } catch (_) {
        return false;
      } finally {
        socket?.destroy();
      }
    } finally {
      client.close(force: true);
    }
  }

  /// Verifies backend identity and USB route support via `GET /api/system/info`.
  static Future<bool> isAlive() async => verifyBackendIdentity();

  static Future<bool> verifyBackendIdentity({
    String host = '127.0.0.1',
    int port = 8080,
    Duration timeout = const Duration(milliseconds: 1000),
  }) async {
    final client = HttpClient()..connectionTimeout = timeout;
    try {
      final req = await client
          .getUrl(Uri.parse('http://$host:$port/api/system/info'))
          .timeout(timeout);
      final res = await req.close().timeout(timeout);
      if (res.statusCode == 200) {
        final body = await res.transform(utf8.decoder).join();
        final data = jsonDecode(body) as Map<String, dynamic>;
        backendInfo = data;
        final routes =
            (data['usb_routes'] as List?)?.map((e) => e.toString()).toList() ??
                const [];
        final hasConnect = routes.contains('/api/usb/connect') &&
            data['usb_endpoints_available'] == true;
        hasUsbConnectRoute = hasConnect;
        if (!hasConnect) {
          backendMismatchError =
              'BACKEND VERSION MISMATCH — USB CONNECT ENDPOINT NOT AVAILABLE';
          return false;
        }
        backendMismatchError = null;
        return true;
      } else if (res.statusCode == 404) {
        await res.drain<void>();
        backendInfo = null;
        hasUsbConnectRoute = false;
        backendMismatchError =
            'BACKEND VERSION MISMATCH — USB CONNECT ENDPOINT NOT AVAILABLE (HTTP 404)';
        return false;
      } else {
        await res.drain<void>();
        backendInfo = null;
        hasUsbConnectRoute = false;
        backendMismatchError =
            'UNEXPECTED BACKEND RESPONSE: HTTP ${res.statusCode}';
        return false;
      }
    } catch (_) {
      backendInfo = null;
      hasUsbConnectRoute = false;
      backendMismatchError = null;
      return false;
    } finally {
      client.close(force: true);
    }
  }

  /// Checks if port 8080 is reachable via `/health`.
  static Future<bool> isPort8080Active() async {
    final client = HttpClient()
      ..connectionTimeout = const Duration(milliseconds: 600);
    try {
      final req = await client
          .getUrl(Uri.parse('http://127.0.0.1:8080/health'))
          .timeout(const Duration(milliseconds: 600));
      final res = await req.close().timeout(const Duration(milliseconds: 600));
      await res.drain<void>();
      return true;
    } catch (_) {
      return false;
    } finally {
      client.close(force: true);
    }
  }

  /// Detects and terminates stale SecureLink backend processes on port 8080.
  /// Never terminates unrelated applications.
  static Future<bool> cleanupStaleSecurelinkProcess() async {
    if (!Platform.isWindows) return false;
    try {
      final netstatRes = await Process.run('netstat', ['-ano', '-p', 'tcp']);
      final lines = (netstatRes.stdout as String).split('\n');
      int? targetPid;
      for (final line in lines) {
        if ((line.contains(':8080') ||
                line.contains('127.0.0.1:8080') ||
                line.contains('0.0.0.0:8080')) &&
            line.contains('LISTENING')) {
          final parts = line.trim().split(RegExp(r'\s+'));
          if (parts.isNotEmpty) {
            targetPid = int.tryParse(parts.last);
            if (targetPid != null && targetPid > 0) break;
          }
        }
      }

      if (targetPid == null) {
        debugPrint('[SERVER] No process found listening on port 8080.');
        return false;
      }

      final cimRes = await Process.run('powershell', [
        '-NoProfile',
        '-Command',
        "(Get-CimInstance Win32_Process -Filter 'ProcessId = $targetPid').CommandLine",
      ]);
      final cmdLine = (cimRes.stdout as String).toLowerCase();
      debugPrint('[SERVER] Process on 8080 (PID $targetPid) CommandLine: $cmdLine');

      if (cmdLine.contains('server.py') || cmdLine.contains('securelink')) {
        debugPrint(
            '[SERVER] Terminating stale SecureLink backend process PID $targetPid...');
        await Process.run('taskkill', ['/PID', '$targetPid', '/T', '/F']);
        await Future.delayed(const Duration(milliseconds: 1500));
        return true;
      } else {
        debugPrint(
            '[SERVER] Port 8080 is occupied by an unrelated process (PID $targetPid)!');
        backendMismatchError =
            'PORT 8080 OCCUPIED BY UNRELATED PROCESS (PID $targetPid)';
        return false;
      }
    } catch (e) {
      debugPrint('[SERVER] Error during stale process cleanup: $e');
      return false;
    }
  }

  /// Ensures the local backend is running on Windows/desktop.
  /// Probes `/api/usb/status` (~500 ms) first; if already running, attaches
  /// without spawning a duplicate process or taking ownership.
  static Future<void> startServerIfNeeded({
    required VoidCallback onStatusChanged,
    String host = '127.0.0.1',
    int port = 8080,
    BackendProbe? probeFn,
    Future<bool> Function()? identityFn,
    ProcessStarter? processStarter,
    BackendLaunchTarget? launchTarget,
    Map<String, String>? extraEnvironment,
    Duration startupTimeout = const Duration(seconds: 120),
  }) async {
    if (!Platform.isWindows && !Platform.isLinux && !Platform.isMacOS) {
      return;
    }

    final probe = probeFn ?? (() => probeBackend(host: host, port: port));
    final verifyIdentity =
        identityFn ?? (() => verifyBackendIdentity(host: host, port: port));

    // 1. Fast pre-spawn probe: attach cleanly if server.py is already running.
    if (await probe()) {
      await verifyIdentity();
      statusMessage = backendMismatchError ?? 'AI Server Online';
      isStarting = false;
      onStatusChanged();
      return;
    }

    // 2. If port 8080 responds on /health without /api/usb/status, inspect/clean stale process.
    if (probeFn == null && port == 8080 && await isPort8080Active()) {
      if (await verifyIdentity()) {
        statusMessage = 'AI Server Online';
        isStarting = false;
        onStatusChanged();
        return;
      }
      debugPrint(
          '[SERVER] Incompatible or stale process detected on port 8080. Cleaning up...');
      final killed = await cleanupStaleSecurelinkProcess();
      if (!killed &&
          backendMismatchError != null &&
          backendMismatchError!.contains('UNRELATED PROCESS')) {
        statusMessage = backendMismatchError!;
        onStatusChanged();
        return;
      }
    }

    if (isStarting || _ownedBackendProcess != null) return;
    _intentionalStop = false;
    lastUnexpectedExitCode = null;
    lastUnexpectedExitMessage = null;
    isStarting = true;
    statusMessage = 'Starting AI Engine...';
    onStatusChanged();

    try {
      final target = launchTarget ?? resolveBackendLaunchTarget();
      if (target == null) {
        debugPrint('[SERVER] Could not locate securelinkdb/server.py or server.exe');
        isStarting = false;
        statusMessage = 'Server script not found';
        onStatusChanged();
        return;
      }

      final shutdownToken = _generateShutdownToken();
      final env = <String, String>{
        ...Platform.environment,
        'SECURELINK_PARENT_PID': '$pid',
        'SECURELINK_SHUTDOWN_TOKEN': shutdownToken,
        ...?extraEnvironment,
      };

      debugPrint(
          '[SERVER] Auto-starting AI Server: ${target.executable} ${target.arguments.join(" ")} in ${target.workingDirectory}');

      final starter = processStarter ?? _defaultProcessStarter;
      final startedProc = await starter(
        target.executable,
        target.arguments,
        workingDirectory: target.workingDirectory,
        environment: env,
        mode: ProcessStartMode.normal,
      );
      _ownedBackendProcess = startedProc;
      _ownedShutdownToken = shutdownToken;
      _ownedHost = host;
      _ownedPort = port;

      // Pipe stdout/stderr asynchronously to debug logs without blocking UI.
      startedProc.stdout
          .transform(const Utf8Decoder(allowMalformed: true))
          .transform(const LineSplitter())
          .listen(
            (line) => debugPrint('[AI-SERVER] $line'),
            onError: (_) {},
          );

      startedProc.stderr
          .transform(const Utf8Decoder(allowMalformed: true))
          .transform(const LineSplitter())
          .listen(
            (line) => debugPrint('[AI-SERVER-ERR] $line'),
            onError: (_) {},
          );

      unawaited(
        startedProc.exitCode.then((code) {
          final wasIntentional =
              _intentionalStop || !identical(_ownedBackendProcess, startedProc);
          debugPrint('[SERVER] Owned backend process exited with code: $code');
          if (identical(_ownedBackendProcess, startedProc)) {
            _ownedBackendProcess = null;
            _ownedShutdownToken = null;
          }
          isStarting = false;
          if (!wasIntentional) {
            lastUnexpectedExitCode = code;
            lastUnexpectedExitMessage =
                'AI Server exited unexpectedly (code $code)';
            statusMessage = lastUnexpectedExitMessage!;
            debugPrint(
                '[SERVER-WARN] Spawned server.py (PID ${startedProc.pid}) exited unexpectedly with code $code! Check backend logs above.');
            try {
              onStatusChanged();
            } catch (_) {}
          }
        }),
      );

      // Non-blocking async poll while Faster-Whisper + TagalogBERT load on CUDA.
      final stopwatch = Stopwatch()..start();
      while (stopwatch.elapsed < startupTimeout) {
        await Future.delayed(const Duration(milliseconds: 500));
        if (_ownedBackendProcess == null) {
          break;
        }
        final elapsedSec = (stopwatch.elapsedMilliseconds / 1000).round();
        statusMessage = 'Loading AI Models (${elapsedSec}s)...';
        onStatusChanged();
        if (await verifyIdentity() || await probe()) {
          debugPrint(
              '[SERVER] AI Server initialized, verified, and online in ${elapsedSec}s!');
          isStarting = false;
          statusMessage = backendMismatchError ?? 'AI Server Online';
          onStatusChanged();
          return;
        }
      }
    } catch (e) {
      debugPrint('[SERVER] Error starting AI server: $e');
    }

    isStarting = false;
    statusMessage =
        lastUnexpectedExitMessage ?? backendMismatchError ?? 'Awaiting Server (8080)';
    onStatusChanged();
  }

  static Future<bool> _sendGracefulShutdown(
    String host,
    int port,
    String token,
  ) async {
    final client = HttpClient()
      ..connectionTimeout = const Duration(milliseconds: 400);
    try {
      final req = await client
          .postUrl(Uri.parse('http://$host:$port/api/system/shutdown'))
          .timeout(const Duration(milliseconds: 400));
      req.headers.set('X-Shutdown-Token', token);
      final res = await req.close().timeout(const Duration(milliseconds: 400));
      await res.drain<void>();
      return res.statusCode == 200;
    } catch (_) {
      return false;
    } finally {
      client.close(force: true);
    }
  }

  static Future<bool> _waitForPortReleased(
    String host,
    int port, {
    Duration timeout = const Duration(milliseconds: 1500),
  }) async {
    final sw = Stopwatch()..start();
    while (sw.elapsed < timeout) {
      final active = await probeBackend(
        host: host,
        port: port,
        timeout: const Duration(milliseconds: 150),
      );
      if (!active) return true;
      await Future.delayed(const Duration(milliseconds: 100));
    }
    return false;
  }

  /// Terminates only the backend process spawned by this app (never an
  /// externally started `server.py`). Coalesces concurrent close calls, tries
  /// graceful `/api/system/shutdown` first, then forces full process-tree kill
  /// (`taskkill /PID <pid> /T /F` on Windows) and confirms port release.
  static Future<void> stopServer() {
    if (_stoppingFuture != null) {
      return _stoppingFuture!;
    }
    final future = _stopServerInternal();
    _stoppingFuture = future;
    return future.whenComplete(() {
      if (identical(_stoppingFuture, future)) {
        _stoppingFuture = null;
      }
    });
  }

  static Future<void> _stopServerInternal() async {
    _intentionalStop = true;
    final proc = _ownedBackendProcess;
    if (proc == null) return;

    final shutdownToken = _ownedShutdownToken;
    final host = _ownedHost;
    final port = _ownedPort;
    final childPid = proc.pid;

    _ownedBackendProcess = null;
    _ownedShutdownToken = null;
    isStarting = false;
    debugPrint('[SERVER] Stopping owned AI server process tree (PID: $childPid)...');

    var exited = false;

    // 1. Attempt graceful HTTP shutdown so server.py releases COM/8080/8081/8888 cleanly.
    if (shutdownToken != null) {
      final sent = await _sendGracefulShutdown(host, port, shutdownToken);
      if (sent) {
        try {
          await proc.exitCode.timeout(const Duration(milliseconds: 1500));
          exited = true;
        } catch (_) {}
      }
    }

    // 2. Fallback: force-kill full process tree if graceful shutdown did not finish.
    if (!exited) {
      if (Platform.isWindows) {
        try {
          await Process.run('taskkill', ['/PID', '$childPid', '/T', '/F']);
        } catch (_) {}
        try {
          proc.kill();
        } catch (_) {}
        try {
          await proc.exitCode.timeout(const Duration(milliseconds: 800));
        } catch (_) {}
      } else {
        try {
          proc.kill(ProcessSignal.sigterm);
        } catch (_) {}
        try {
          await proc.exitCode.timeout(const Duration(milliseconds: 800));
        } catch (_) {
          try {
            proc.kill(ProcessSignal.sigkill);
          } catch (_) {}
        }
      }
    }

    await _waitForPortReleased(host, port);
  }

  /// Synchronous shutdown fallback for `State.dispose()` when async awaits cannot run.
  static void stopServerSync() {
    _intentionalStop = true;
    final proc = _ownedBackendProcess;
    if (proc == null) return;
    _ownedBackendProcess = null;
    _ownedShutdownToken = null;
    isStarting = false;
    final childPid = proc.pid;
    debugPrint('[SERVER] Stopping owned AI server process tree synchronously (PID: $childPid)...');
    if (Platform.isWindows) {
      try {
        Process.runSync('taskkill', ['/PID', '$childPid', '/T', '/F']);
      } catch (_) {
        try {
          proc.kill();
        } catch (_) {}
      }
    } else {
      try {
        proc.kill();
      } catch (_) {}
    }
  }
}
