import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:securelinkdb/mobile/models/device_model.dart';
import 'package:securelinkdb/mobile/screens/battery_tracker_screen.dart';
import 'package:securelinkdb/mobile/services/mobile_server_service.dart';

void main() {
  test('BLE relay proximity and ambiguous online status are not direct hub links', () {
    final relay = DeviceStatus.fromJson({
      'id': 'PIN-TEST',
      'online': true,
      'relay_online': true,
      'connection_source': 'MOBILE_BLE_RELAY',
    });
    final ambiguous = DeviceStatus.fromJson({'online': true});
    expect(relay.hasDirectHubConnection, isFalse);
    expect(ambiguous.hasDirectHubConnection, isFalse);
    expect(relay.lastSeen, 'Unknown');
    expect(relay.batteryWithRuntime, 'Battery unknown');
  });

  test('direct source is recognized, but runtime estimates stay hidden', () {
    final pin = DeviceStatus.fromJson({
      'id': 'PIN-TEST',
      'online': true,
      'direct_online': true,
      'connection_source': 'ESP32_DIRECT',
      'battery': 82,
      'estRuntime': '5h 30m',
    });
    expect(pin.hasDirectHubConnection, isTrue);
    expect(pin.batteryWithRuntime, '82%');
    expect(pin.estRuntime, '--');
  });

  testWidgets('unknown battery is not shown as a flat fleet or an invented runtime', (tester) async {
    final service = MobileServerService();
    service.resetStateForTest();
    addTearDown(service.resetStateForTest);
    service.updatePinTelemetryFromBle(pinId: 'PIN-TEST', rssi: -62);
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: BatteryTrackerScreen(service: service)),
    ));
    expect(find.text('Battery unknown'), findsOneWidget);
    expect(find.text('0%'), findsNothing);
    expect(find.text('Runtime has not been measured'), findsOneWidget);
    expect(find.text('~6 to 8 Hours Continuous'), findsNothing);
  });
}
