import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:securelinkdb/mobile/services/mobile_server_service.dart';
import 'package:securelinkdb/mobile/widgets/mobile_components.dart';
import 'package:securelinkdb/services/ble_provisioning_service.dart';

void main() {
  setUp(() {
    BleProvisioningService().resetForTest();
  });

  tearDown(() {
    BleProvisioningService().resetForTest();
  });
  test('BleProvisioningService.parseStatusPayload maps all firmware notifications accurately', () {
    final ready = BleProvisioningService.parseStatusPayload('READY');
    expect(ready.stage, BleProvisionStage.connecting);
    expect(ready.isError, isFalse);

    final saved = BleProvisioningService.parseStatusPayload('SAVED');
    expect(saved.stage, BleProvisionStage.sendingWifi);
    expect(saved.message, 'Sending Wi-Fi');

    final connecting = BleProvisioningService.parseStatusPayload('CONNECTING');
    expect(connecting.stage, BleProvisionStage.joiningWifi);
    expect(connecting.message, 'Pin Joining Wi-Fi');

    final connected = BleProvisioningService.parseStatusPayload('CONNECTED:192.168.1.42');
    expect(connected.stage, BleProvisionStage.connected);
    expect(connected.connectedIp, '192.168.1.42');
    expect(connected.message, 'Connected! (192.168.1.42)');

    final timeout = BleProvisioningService.parseStatusPayload('FAILED:WIFI_TIMEOUT');
    expect(timeout.stage, BleProvisionStage.failed);
    expect(timeout.isError, isTrue);
    expect(timeout.isWifiTimeout, isTrue);
    expect(
      timeout.message,
      'Could not join Wi-Fi. Check the password and ensure the network is 2.4 GHz (not 5 GHz or a browser-login portal).',
    );
  });

  test('BleProvisioningService.matchesScanAdvert matches Service UUID and SecureLink prefix case-insensitively', () {
    expect(
      BleProvisioningService.matchesScanAdvert(
        advName: 'SecureLink-F360',
        platformName: '',
        serviceUuids: const <String>[],
      ),
      isTrue,
    );
    expect(
      BleProvisioningService.matchesScanAdvert(
        advName: '',
        platformName: 'securelink-a1b2',
        serviceUuids: const <String>[],
      ),
      isTrue,
    );
    expect(
      BleProvisioningService.matchesScanAdvert(
        advName: '',
        platformName: '',
        serviceUuids: const <String>['4FAFC201-1FB5-459E-8FCC-C5C9C331914B'],
      ),
      isTrue,
    );
    expect(
      BleProvisioningService.matchesScanAdvert(
        advName: '',
        platformName: '',
        serviceUuids: const <String>['4fafc2011fb5459e8fccc5c9c331914b'],
      ),
      isTrue,
    );
    expect(
      BleProvisioningService.matchesScanAdvert(
        advName: 'OtherBeacon',
        platformName: 'OtherBeacon',
        serviceUuids: const <String>['0000180f-0000-1000-8000-00805f9b34fb'],
      ),
      isFalse,
    );
  });

  test('BleProvisioningService.splitIntoMtuChunks splits MTU 23 payloads cleanly and sends MTU 512 in one write', () {
    final jsonPayload = jsonEncode(<String, dynamic>{
      'ssid': 'Campus_WiFi_24G',
      'password': 'SuperSecretPassword!',
      'host': 'https://example-school-tunnel.trycloudflare.com',
    });
    final bytes = utf8.encode(jsonPayload);

    final mtu23Chunks = BleProvisioningService.splitIntoMtuChunks(bytes, 23);
    expect(mtu23Chunks.length, greaterThan(1));
    expect(mtu23Chunks.every((c) => c.length <= 20), isTrue);
    final reassembled = utf8.decode(
      mtu23Chunks.expand((c) => c).toList(),
    );
    expect(reassembled, equals(jsonPayload));

    final mtu512Chunks = BleProvisioningService.splitIntoMtuChunks(bytes, 512);
    expect(mtu512Chunks.length, 1);
    expect(utf8.decode(mtu512Chunks.first), equals(jsonPayload));
  });

  test('PinNetworkSetupSheet.parseServerEndpoint parses bare LAN IPs, ports, and HTTPS tunnels cleanly', () {
    final bareIp = PinNetworkSetupSheet.parseServerEndpoint(
      '192.168.7.10',
      fallbackHost: '10.0.0.1',
      fallbackPort: 8080,
    );
    expect(bareIp.host, '192.168.7.10');
    expect(bareIp.port, 8080);

    final ipWithPort = PinNetworkSetupSheet.parseServerEndpoint(
      '192.168.7.10:9090',
      fallbackHost: '10.0.0.1',
      fallbackPort: 8080,
    );
    expect(ipWithPort.host, '192.168.7.10');
    expect(ipWithPort.port, 9090);

    final tunnel = PinNetworkSetupSheet.parseServerEndpoint(
      'https://demo-tunnel.trycloudflare.com',
      fallbackHost: '192.168.7.10',
      fallbackPort: 8080,
    );
    expect(tunnel.host, 'https://demo-tunnel.trycloudflare.com');
    expect(tunnel.port, 443);

    final empty = PinNetworkSetupSheet.parseServerEndpoint(
      '   ',
      fallbackHost: '192.168.7.10',
      fallbackPort: 8080,
    );
    expect(empty.host, '192.168.7.10');
    expect(empty.port, 8080);
  });

  testWidgets('Network Tab Section B shows Bluetooth Direct Pairing and auto-fills Server Host', (WidgetTester tester) async {
    SharedPreferences.setMockInitialValues(<String, Object>{});
    final service = MobileServerService();
    addTearDown(service.dispose);
    service.updateHost('https://demo-tunnel.trycloudflare.com');

    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(() {
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
    });

    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData.dark(),
        home: Scaffold(
          body: PinNetworkSetupSheet(
            service: service,
            embeddedInTab: true,
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('SECTION B • PIN WI-FI PROVISIONING (BLUETOOTH)'), findsOneWidget);
    expect(find.text('Scan for Nearby Pin (Bluetooth)'), findsOneWidget);
    expect(find.text('Deploy Wi-Fi to Pin'), findsOneWidget);
    expect(find.text('Reset Pin Wi-Fi'), findsOneWidget);
    expect(find.textContaining('192.168.4.1'), findsNothing);
    expect(find.textContaining('https://demo-tunnel.trycloudflare.com'), findsWidgets);
    expect(tester.takeException(), isNull);

    // Submitting SSID without a selected BLE pin or online server prompts Bluetooth scan
    await tester.enterText(find.widgetWithText(TextField, 'Wi-Fi SSID'), 'Campus24G');
    await tester.ensureVisible(find.text('Deploy Wi-Fi to Pin'));
    await tester.tap(find.text('Deploy Wi-Fi to Pin'));
    await tester.pump(const Duration(milliseconds: 300));
    expect(
      find.text('Tap "Scan for Nearby Pin (Bluetooth)" and select a SecureLink pin first.'),
      findsOneWidget,
    );
  });

  test('BlePinState.tryParseJsonStatus parses full firmware telemetry JSON cleanly', () {
    final json = jsonEncode(<String, dynamic>{
      'type': 'status',
      'device_id': 'pin-f360',
      'muted': true,
      'offline_mode': true,
      'recording': false,
      'wifi_connected': true,
      'ssid': 'HomeWiFi_24G',
      'ip': '192.168.1.77',
      'server_online': false,
      'battery': 84,
      'offline_files': 3,
    });

    final parsed = BlePinState.tryParseJsonStatus(json);
    expect(parsed, isNotNull);
    expect(parsed!.deviceId, 'PIN-F360');
    expect(parsed.muted, isTrue);
    expect(parsed.offlineMode, isTrue);
    expect(parsed.recording, isFalse);
    expect(parsed.wifiConnected, isTrue);
    expect(parsed.wifiSsid, 'HomeWiFi_24G');
    expect(parsed.ipAddress, '192.168.1.77');
    expect(parsed.serverOnline, isFalse);
    expect(parsed.batteryPct, 84);
    expect(parsed.offlineFiles, 3);

    expect(BlePinState.tryParseJsonStatus('CONNECTED:192.168.1.10'), isNull);
    expect(BlePinState.tryParseJsonStatus('{"foo":"bar"}'), isNull);
  });

  test('BleProvisioningService.parseStatusPayload maps JSON status while keeping plain-text semantics', () {
    final jsonStatus = BleProvisioningService.parseStatusPayload(
      jsonEncode(<String, dynamic>{
        'device_id': 'PIN-F360',
        'muted': true,
        'offline_mode': true,
        'ip': '192.168.1.88',
      }),
    );
    expect(jsonStatus.stage, BleProvisionStage.connected);
    expect(jsonStatus.rawStatus, 'BLE_STATUS');
    expect(jsonStatus.message, 'BLE Connected • Mic Muted (Offline Mode)');
    expect(jsonStatus.connectedIp, '192.168.1.88');

    expect(
      BleProvisioningService.parseStatusPayload('READY').stage,
      BleProvisionStage.connecting,
    );
    expect(
      BleProvisioningService.parseStatusPayload('FAILED:WIFI_TIMEOUT').isWifiTimeout,
      isTrue,
    );
  });

  test('BleProvisioningService.setPinMuted updates connected state and notifies listeners via test hook', () async {
    final ble = BleProvisioningService();
    int notifyCount = 0;
    void listener() => notifyCount++;
    ble.addListener(listener);
    addTearDown(() => ble.removeListener(listener));

    bool? requestedMute;
    ble.setConnectedPinForTest(
      state: BlePinState(
        deviceId: 'PIN-F360',
        muted: false,
        offlineMode: true,
        recording: true,
        updatedAt: DateTime.now(),
      ),
      onSetMuted: (muted) async {
        requestedMute = muted;
        return true;
      },
    );

    expect(ble.isPinConnected, isTrue);
    expect(ble.isConnectedPinMuted, isFalse);

    final ok = await ble.setPinMuted(true);
    expect(ok, isTrue);
    expect(requestedMute, isTrue);
    expect(ble.isConnectedPinMuted, isTrue);
    expect(ble.connectedPinState?.recording, isFalse);
    expect(notifyCount, greaterThanOrEqualTo(2));
  });

  test('BleProvisioningService reassembles fragmented MTU-23 JSON status notifications', () {
    final ble = BleProvisioningService();
    final fullJson = jsonEncode(<String, dynamic>{
      'type': 'status',
      'device_id': 'PIN-F360',
      'muted': true,
      'offline_mode': true,
      'recording': false,
      'wifi_connected': true,
      'ssid': 'Campus_WiFi_Long_Name_24G',
      'ip': '192.168.100.42',
      'server_online': false,
      'battery': 91,
      'offline_files': 4,
    });
    final bytes = utf8.encode(fullJson);
    final chunks = BleProvisioningService.splitIntoMtuChunks(bytes, 23);
    expect(chunks.length, greaterThan(5));

    for (final chunk in chunks) {
      ble.handleIncomingStatusBytesForTest(chunk);
    }

    final st = ble.connectedPinState;
    expect(st, isNotNull);
    expect(st!.deviceId, 'PIN-F360');
    expect(st.muted, isTrue);
    expect(st.offlineMode, isTrue);
    expect(st.recording, isFalse);
    expect(st.wifiConnected, isTrue);
    expect(st.wifiSsid, 'Campus_WiFi_Long_Name_24G');
    expect(st.ipAddress, '192.168.100.42');
    expect(st.batteryPct, 91);
    expect(st.offlineFiles, 4);
  });

  test('Plain-text FAILED:EMPTY_SSID clears stale truncated JSON buffer and emits failure', () {
    final ble = BleProvisioningService();
    // Simulate a prior truncated JSON status notification missing its closing brace
    ble.handleIncomingStatusBytesForTest(
      utf8.encode('{"type":"status","device_id":"PIN-F360"'),
    );
    expect(ble.connectedPinState, isNull);

    // Next notification is plain-text FAILED:EMPTY_SSID from legacy firmware
    ble.handleIncomingStatusBytesForTest(utf8.encode('FAILED:EMPTY_SSID'));
    expect(ble.status.stage, BleProvisionStage.failed);
    expect(ble.status.rawStatus, 'FAILED:EMPTY_SSID');
    expect(ble.status.isError, isTrue);
  });

  test('BleProvisioningService.init loads persisted BLE pin and user disconnect clears it', () async {
    SharedPreferences.setMockInitialValues(<String, Object>{
      'ble_saved_pin_id': 'AA:BB:CC:DD:EE:FF',
      'ble_saved_pin_name': 'SecureLink-F360',
      'ble_auto_reconnect': true,
    });
    final ble = BleProvisioningService();
    await ble.init();

    expect(ble.hasSavedBlePin, isTrue);
    expect(ble.savedBlePinId, 'AA:BB:CC:DD:EE:FF');
    expect(ble.savedBlePinName, 'SecureLink-F360');

    await ble.disconnectPin(userInitiated: true);
    expect(ble.hasSavedBlePin, isFalse);
    expect(ble.savedBlePinId, isNull);
    expect(ble.savedBlePinName, isNull);

    final prefs = await SharedPreferences.getInstance();
    expect(prefs.getString('ble_saved_pin_id'), isNull);
    expect(prefs.getString('ble_saved_pin_name'), isNull);
    expect(prefs.getBool('ble_auto_reconnect'), isNull);
  });
}
