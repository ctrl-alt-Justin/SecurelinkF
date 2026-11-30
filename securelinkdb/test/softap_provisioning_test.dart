import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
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
}
