import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:securelinkdb/backend_launcher.dart';

String _p(List<String> parts) => parts.join(Platform.pathSeparator);

void main() {
  group('resolveServerDirectory & resolveBackendLaunchTarget', () {
    test('resolves server.py from securelinkdb cwd (flutter run -d windows)', () {
      final tmp = Directory.systemTemp.createTempSync('sl_dev_');
      addTearDown(() => tmp.deleteSync(recursive: true));

      final securelinkDir = Directory(_p([tmp.path, 'securelinkdb']))
        ..createSync(recursive: true);
      File(_p([securelinkDir.path, 'server.py'])).writeAsStringSync('# mock');

      final resolved = resolveServerDirectory(
        executablePath: _p([tmp.path, 'flutter_tester.exe']),
        currentDirectory: securelinkDir.path,
      );
      expect(resolved, equals(securelinkDir.path));
    });

    test('resolves server.py from packaged Windows Release runner directory', () {
      final tmp = Directory.systemTemp.createTempSync('sl_rel_');
      addTearDown(() => tmp.deleteSync(recursive: true));

      final securelinkDir = Directory(_p([tmp.path, 'securelinkdb']))
        ..createSync(recursive: true);
      File(_p([securelinkDir.path, 'server.py'])).writeAsStringSync('# mock');

      final releaseDir = Directory(_p([
        securelinkDir.path,
        'build',
        'windows',
        'x64',
        'runner',
        'Release',
      ]))
        ..createSync(recursive: true);
      final exePath = _p([releaseDir.path, 'securelinkdb.exe']);

      final unrelatedCwd = Directory(_p([tmp.path, 'unrelated']))
        ..createSync(recursive: true);

      final resolved = resolveServerDirectory(
        executablePath: exePath,
        currentDirectory: unrelatedCwd.path,
      );
      expect(resolved, equals(securelinkDir.path));

      final target = resolveBackendLaunchTarget(
        executablePath: exePath,
        currentDirectory: unrelatedCwd.path,
        whichLookup: (_) => const [],
        isWindows: true,
      )!;
      expect(target.workingDirectory, equals(securelinkDir.path));
      expect(target.arguments, contains('server.py'));
    });

    test('prefers project venv Python over PATH and skips WindowsApps alias', () {
      final tmp = Directory.systemTemp.createTempSync('sl_py_');
      addTearDown(() => tmp.deleteSync(recursive: true));

      final serverDir = Directory(_p([tmp.path, 'securelinkdb']))
        ..createSync(recursive: true);
      File(_p([serverDir.path, 'server.py'])).writeAsStringSync('# mock');

      // 1. No venv: skips WindowsApps store alias, picks real python on PATH
      final (exePathOnly, argsPathOnly) = resolvePythonCommand(
        serverDir.path,
        virtualEnv: '',
        isWindows: true,
        whichLookup: (cmd) {
          if (cmd == 'python') {
            return [
              r'C:\Users\Admin\AppData\Local\Microsoft\WindowsApps\python.exe',
              r'C:\Python312\python.exe',
            ];
          }
          return const [];
        },
      );
      expect(exePathOnly, equals(r'C:\Python312\python.exe'));
      expect(argsPathOnly, equals(const ['server.py']));

      // 2. No python on PATH: falls back to py -3
      final (exePy, argsPy) = resolvePythonCommand(
        serverDir.path,
        virtualEnv: '',
        isWindows: true,
        whichLookup: (cmd) {
          if (cmd == 'py') return [r'C:\Windows\py.exe'];
          return const [];
        },
      );
      expect(exePy, equals(r'C:\Windows\py.exe'));
      expect(argsPy, equals(const ['-3', 'server.py']));

      // 3. Project .venv exists: prefers venv Python
      final venvPython = File(_p([serverDir.path, '.venv', 'Scripts', 'python.exe']))
        ..createSync(recursive: true);
      final (exeVenv, argsVenv) = resolvePythonCommand(
        serverDir.path,
        virtualEnv: '',
        isWindows: true,
        whichLookup: (_) => [r'C:\Python312\python.exe'],
      );
      expect(exeVenv, equals(venvPython.path));
      expect(argsVenv, equals(const ['server.py']));
    });
  });

  group('ServerManager probe, attach, spawn & clean shutdown', () {
    tearDown(() async {
      await ServerManager.stopServer();
      ServerManager.isStarting = false;
      ServerManager.backendMismatchError = null;
      ServerManager.backendInfo = null;
      ServerManager.hasUsbConnectRoute = false;
    });

    test('probeBackend detects /api/usb/status within timeout and handles closed ports', () async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      addTearDown(() async => server.close(force: true));

      unawaited(
        server.forEach((req) async {
          if (req.uri.path == '/api/usb/status') {
            req.response
              ..statusCode = HttpStatus.ok
              ..write(jsonEncode({'status': 'success'}));
          } else {
            req.response.statusCode = HttpStatus.notFound;
          }
          await req.response.close();
        }),
      );

      final boundPort = server.port;
      final up = await ServerManager.probeBackend(
        host: '127.0.0.1',
        port: boundPort,
        timeout: const Duration(milliseconds: 500),
      );
      expect(up, isTrue);

      await server.close(force: true);
      final down = await ServerManager.probeBackend(
        host: '127.0.0.1',
        port: boundPort,
        timeout: const Duration(milliseconds: 300),
      );
      expect(down, isFalse);
    });

    test('attaches without spawning when backend is already running and never stops external server', () async {
      var spawnCount = 0;
      await ServerManager.startServerIfNeeded(
        onStatusChanged: () {},
        probeFn: () async => true,
        identityFn: () async => true,
        processStarter: (
          exe,
          args, {
          workingDirectory,
          environment,
          mode = ProcessStartMode.normal,
        }) async {
          spawnCount++;
          throw StateError('Should not spawn when backend is already reachable');
        },
      );

      expect(spawnCount, equals(0));
      expect(ServerManager.hasOwnedBackendProcess, isFalse);
      expect(ServerManager.statusMessage, equals('AI Server Online'));

      // stopServer should be a safe no-op when Flutter does not own the process.
      await ServerManager.stopServer();
      expect(ServerManager.hasOwnedBackendProcess, isFalse);
    });

    test('spawns owned process when absent and cleanly terminates it on stopServer()', () async {
      var probeCalls = 0;
      var spawned = false;

      await ServerManager.startServerIfNeeded(
        onStatusChanged: () {},
        probeFn: () async {
          probeCalls++;
          return probeCalls >= 2;
        },
        identityFn: () async => probeCalls >= 2,
        launchTarget: BackendLaunchTarget(
          executable: Platform.isWindows ? 'cmd' : 'sh',
          arguments: Platform.isWindows
              ? const ['/c', 'echo READY && ping -n 20 127.0.0.1 >nul']
              : const ['-c', 'echo READY; sleep 20'],
          workingDirectory: Directory.current.path,
        ),
        processStarter: (
          exe,
          args, {
          workingDirectory,
          environment,
          mode = ProcessStartMode.normal,
        }) {
          spawned = true;
          expect(environment?['SECURELINK_PARENT_PID'], isNotEmpty);
          expect(environment?['SECURELINK_SHUTDOWN_TOKEN'], isNotEmpty);
          return Process.start(
            exe,
            args,
            workingDirectory: workingDirectory,
            environment: environment,
            mode: mode,
          );
        },
        startupTimeout: const Duration(seconds: 5),
      );

      expect(spawned, isTrue);
      expect(ServerManager.hasOwnedBackendProcess, isTrue);
      expect(ServerManager.statusMessage, equals('AI Server Online'));

      await ServerManager.stopServer();
      expect(ServerManager.hasOwnedBackendProcess, isFalse);
    });

    test('two consecutive launch-and-stop cycles immediately release ports without WinError 10048', () async {
      // Reserve an ephemeral free TCP port, release it, then launch twice in a row.
      final probeSock = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
      final testPort = probeSock.port;
      await probeSock.close();

      final targetDir = resolveServerDirectory() ?? Directory.current.path;
      final (pyExe, _) = resolvePythonCommand(targetDir);

      // Minimal Python HTTP server matching /api/usb/status, /api/system/info, and /api/system/shutdown
      final tmp = Directory.systemTemp.createTempSync('sl_cycle_');
      addTearDown(() => tmp.deleteSync(recursive: true));
      final mockServerScript = File(_p([tmp.path, 'mock_backend.py']))
        ..writeAsStringSync('''
import http.server, json, os, threading

TOKEN = os.environ.get("SECURELINK_SHUTDOWN_TOKEN", "")
PORT = int(os.environ.get("TEST_PORT", "0"))
httpd = None

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        if self.path == "/api/usb/status":
            body = json.dumps({"status": "success"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/system/info":
            body = json.dumps({"usb_routes": ["/api/usb/connect"], "usb_endpoints_available": True}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()
    def do_POST(self):
        if self.path == "/api/system/shutdown" and self.headers.get("X-Shutdown-Token") == TOKEN:
            body = b'{"status":"shutting_down"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            threading.Thread(target=httpd.shutdown, daemon=True).start()
        else:
            self.send_response(403)
            self.end_headers()

httpd = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
httpd.serve_forever()
httpd.server_close()
''');

      for (int cycle = 1; cycle <= 2; cycle++) {
        await ServerManager.startServerIfNeeded(
          host: '127.0.0.1',
          port: testPort,
          onStatusChanged: () {},
          launchTarget: BackendLaunchTarget(
            executable: pyExe,
            arguments: [mockServerScript.path],
            workingDirectory: tmp.path,
          ),
          extraEnvironment: {'TEST_PORT': '$testPort'},
          startupTimeout: const Duration(seconds: 8),
        );

        expect(ServerManager.hasOwnedBackendProcess, isTrue, reason: 'Cycle $cycle spawn');
        expect(ServerManager.statusMessage, equals('AI Server Online'), reason: 'Cycle $cycle ready');

        await ServerManager.stopServer();
        expect(ServerManager.hasOwnedBackendProcess, isFalse, reason: 'Cycle $cycle cleanup');
        expect(
          await ServerManager.probeBackend(
            host: '127.0.0.1',
            port: testPort,
            timeout: const Duration(milliseconds: 200),
          ),
          isFalse,
          reason: 'Cycle $cycle port $testPort must be immediately released',
        );
      }
    });

    test('records explicit warning status when spawned process exits unexpectedly', () async {
      final serverSock = await ServerSocket.bind('127.0.0.1', 0);
      final unusedPort = serverSock.port;
      await serverSock.close();

      var statusUpdates = 0;
      await ServerManager.startServerIfNeeded(
        host: '127.0.0.1',
        port: unusedPort,
        onStatusChanged: () => statusUpdates++,
        probeFn: () async => false,
        launchTarget: BackendLaunchTarget(
          executable: Platform.isWindows ? 'cmd' : 'sh',
          arguments: Platform.isWindows
              ? const ['/c', 'echo CRASHING 1>&2 && exit /b 42']
              : const ['-c', 'echo CRASHING >&2; exit 42'],
          workingDirectory: Directory.current.path,
        ),
        startupTimeout: const Duration(seconds: 5),
      );

      expect(ServerManager.hasOwnedBackendProcess, isFalse);
      expect(ServerManager.lastUnexpectedExitCode, equals(42));
      expect(
        ServerManager.lastUnexpectedExitMessage,
        equals('AI Server exited unexpectedly (code 42)'),
      );
      expect(
        ServerManager.statusMessage,
        equals('AI Server exited unexpectedly (code 42)'),
      );
      expect(statusUpdates, greaterThanOrEqualTo(2));
    });
  });
}
