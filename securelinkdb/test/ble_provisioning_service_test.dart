import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:securelinkdb/mobile/services/mobile_server_service.dart';
import 'package:securelinkdb/mobile/widgets/mobile_components.dart';
import 'package:securelinkdb/services/ble_provisioning_service.dart';

void main() {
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
  });
}
