import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:securelinkdb/mobile/models/device_model.dart';
import 'package:securelinkdb/mobile/services/mobile_server_service.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _PassthroughHttpOverrides extends HttpOverrides {}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    SharedPreferences.setMockInitialValues({});
  });

  test('provisionPinWifiSetup submits HTTP POST form-urlencoded body to SoftAP /save', () async {
    await HttpOverrides.runWithHttpOverrides(() async {
      String? receivedMethod;
      String? receivedContentType;
      Map<String, String> receivedParams = const {};

      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      addTearDown(() async => server.close(force: true));
      server.listen((HttpRequest req) async {
        receivedMethod = req.method;
        receivedContentType = req.headers.contentType?.mimeType;
        final body = await utf8.decodeStream(req);
        receivedParams = Uri.splitQueryString(body);
        req.response
          ..statusCode = HttpStatus.ok
          ..write('Saved');
        await req.response.close();
      });

      final service = MobileServerService();
      final result = await service.provisionPinWifiSetup(
        pinId: 'PIN-AB12',
        ssid: 'PhoneHotspot',
        password: 'pass:with:colons',
        pairingCode: '123456',
        apSaveUri: Uri.parse('http://127.0.0.1:${server.port}/save'),
      );

      expect(result['direct_ap'], isTrue);
      expect(receivedMethod, 'POST');
      expect(receivedContentType, 'application/x-www-form-urlencoded');
      expect(receivedParams['ssid'], 'PhoneHotspot');
      expect(receivedParams['pass'], 'pass:with:colons');
      expect(receivedParams['pcode'], '123456');
      expect(receivedParams['server'], isNotEmpty);
      expect(int.tryParse(receivedParams['port'] ?? ''), isNotNull);
    }, _PassthroughHttpOverrides());
  });

  test('provisionPinWifiSetup sets direct_ap false when SoftAP returns non-200', () async {
    await HttpOverrides.runWithHttpOverrides(() async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      addTearDown(() async => server.close(force: true));
      server.listen((HttpRequest req) async {
        await req.drain<void>();
        req.response.statusCode = HttpStatus.methodNotAllowed;
        await req.response.close();
      });

      final service = MobileServerService();
      final result = await service.provisionPinWifiSetup(
        pinId: 'PIN-AB12',
        ssid: 'HomeNet',
        password: 'secret',
        apSaveUri: Uri.parse('http://127.0.0.1:${server.port}/save'),
      );

      expect(result['direct_ap'], isFalse);
    }, _PassthroughHttpOverrides());
  });

  test('deployCheckpoint and provisionPinWifiSetup do not mark UPDATING WI-FI when SoftAP and server both fail', () async {
    await HttpOverrides.runWithHttpOverrides(() async {
      final softApServer = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      addTearDown(() async => softApServer.close(force: true));
      softApServer.listen((HttpRequest req) async {
        await req.drain<void>();
        req.response.statusCode = HttpStatus.methodNotAllowed;
        await req.response.close();
      });

      final closedServer = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final unreachablePort = closedServer.port;
      await closedServer.close(force: true);

      final service = MobileServerService();
      service.setCloudTunnelUrl(null, enable: false);
      service.updateHost('127.0.0.1', unreachablePort);

      const pinId = 'PIN-FAIL-STATE';
      await service.pairPin(pinId, method: 'wifi');
      addTearDown(() async => service.deletePin(pinId));

      final checkpoint = WifiCheckpoint(
        id: 'chk_fail',
        name: 'Campus AP',
        ssid: 'CampusNet',
        pass: 'password123',
        serverIp: '127.0.0.1',
        serverPort: unreachablePort,
      );

      final deployed = await service.deployCheckpoint(
        checkpoint,
        target: pinId,
        apSaveUri: Uri.parse('http://127.0.0.1:${softApServer.port}/save'),
      );
      expect(deployed, isFalse);

      final pinAfter = service.devices.firstWhere((d) => d.id == pinId);
      expect(pinAfter.state, isNot('UPDATING WI-FI'));
      expect(pinAfter.state, 'STANDBY');

      final provResult = await service.provisionPinWifiSetup(
        pinId: 'PIN-FAIL-NEW',
        ssid: 'CampusNet',
        password: 'password123',
        apSaveUri: Uri.parse('http://127.0.0.1:${softApServer.port}/save'),
      );
      expect(provResult['success'], isFalse);
      expect(provResult['direct_ap'], isFalse);
      expect(service.devices.where((d) => d.id == 'PIN-FAIL-NEW'), isEmpty);
    }, _PassthroughHttpOverrides());
  });
}
