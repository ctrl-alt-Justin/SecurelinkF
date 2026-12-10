import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:securelinkdb/mobile/screens/incidents_screen.dart';
import 'package:securelinkdb/mobile/services/mobile_server_service.dart';
import 'package:securelinkdb/mobile/widgets/mobile_components.dart';
import 'package:securelinkdb/services/ble_provisioning_service.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late MobileServerService service;

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    BleProvisioningService().resetForTest();
    service = MobileServerService();
    service.resetStateForTest();
    service.setCloudTunnelUrl(null, enable: false);
  });

  tearDown(() {
    BleProvisioningService().resetForTest();
    service.resetStateForTest();
    service.setCloudTunnelUrl(null, enable: false);
  });

  Widget wrapForCompactPhone(Widget child) {
    return MaterialApp(
      theme: ThemeData(
        brightness: Brightness.dark,
        scaffoldBackgroundColor: MobileDesignSystem.bgDark,
        useMaterial3: true,
      ),
      home: Scaffold(
        backgroundColor: MobileDesignSystem.bgDark,
        body: child,
      ),
    );
  }

  Future<void> pumpTransition(WidgetTester tester) async {
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 450));
  }

  testWidgets('LiveMonitorScreen 3-tab navigation works cleanly at 360x800 (Monitor spotlight, Incidents feed & Dossier, Network tab)', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(() {
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
    });

    service.handleServerMessageForTest({
      'event_type': 'mobile_sync_init',
      'cs_id': 'CS-CAMPUS-01',
      'pin_muted_states': {'PIN-F360': false},
      'devices': [
        {
          'id': 'PIN-F360',
          'online': true,
          'direct_online': true,
          'connection_source': 'ESP32_DIRECT',
          'state': 'VAD ARMED',
          'muted': false,
          'battery': -1,
          'network': 'Campus Wi-Fi',
        },
      ],
      'recent_incidents': [
        {
          'id': 'EVT-662014',
          'device_id': 'PIN-F360',
          'timestamp': '16:04:12',
          'score': 9.2,
          'level': 'DANGER',
          'category': 'Physical Threat',
          'transcript': 'O Brice, papatayin kita! Scheduled.',
          'audio_file': 'EVT-662014.wav',
          'duration': '00:09',
        },
        {
          'id': 'EVT-365280',
          'device_id': 'PIN-F360',
          'timestamp': '16:10:00',
          'score': 6.0,
          'level': 'THREAT',
          'category': 'Verbal Harassment',
          'transcript': 'Wala kang kwenta.',
          'audio_file': 'EVT-365280.wav',
          'duration': '00:03',
        },
        {
          'id': 'EVT-014115',
          'device_id': 'PIN-F360',
          'timestamp': '16:15:20',
          'score': 3.5,
          'level': 'WARNING',
          'category': 'Ambiguous Context (Needs Review)',
          'transcript': 'Other than tapatayin kita.',
          'audio_file': 'EVT-014115.wav',
          'duration': '00:05',
        },
      ],
    });

    await tester.pumpWidget(wrapForCompactPhone(LiveMonitorScreen(service: service)));
    await pumpTransition(tester);

    // Tab 1 (Monitor) — top bar, Hero card, 3-col readiness row, max-1 spotlight, floating bottom nav
    expect(tester.takeException(), isNull);
    expect(find.text('SecureLink'), findsOneWidget);
    expect(find.text('Dashboard connected'), findsOneWidget);
    expect(find.text('PIN-F360 • WI-FI TO HUB'), findsOneWidget);
    expect(find.textContaining('BLE not connected • Wi-Fi joined • App hub: local'), findsOneWidget);
    expect(find.text('LISTENING'), findsOneWidget);
    expect(find.text('MUTE PIN MIC'), findsOneWidget);
    // Real telemetry battery == -1 -> must not show fake 88% or '--%'
    expect(find.text('88%'), findsNothing);
    expect(find.text('Unknown'), findsOneWidget);
    expect(find.text('-1%'), findsNothing);

    // Pipeline readiness strip & bottom navigation bar
    expect(find.text('Central Server'), findsOneWidget);
    expect(find.text('Local LittleFS'), findsOneWidget);
    expect(find.text('OV3660 Camera'), findsOneWidget);
    expect(find.text('Home'), findsOneWidget);
    expect(find.text('Alerts'), findsOneWidget);
    expect(find.text('Setup'), findsOneWidget);

    // Latest Incident Spotlight caps Monitor tab to max 1 card
    expect(find.text('Latest alert'), findsOneWidget);
    expect(find.text('View All (3) →'), findsOneWidget);
    expect(find.text('Physical Threat'), findsOneWidget);
    expect(find.text('Verbal Harassment'), findsNothing);
    expect(find.text('Ambiguous Context (Needs Review)'), findsNothing);

    // Toggle Mute -> MIC MUTED state & amber button label
    await tester.tap(find.text('MUTE PIN MIC'));
    await pumpTransition(tester);
    expect(service.isPinMuted, isTrue);
    expect(find.text('MIC MUTED'), findsOneWidget);
    expect(find.text('MIC MUTED • TAP TO UNMUTE'), findsOneWidget);

    // Jump to Tab 2 (Incidents) via View All (3) ->
    await tester.ensureVisible(find.text('View All (3) →'));
    await tester.tap(find.text('View All (3) →'));
    await pumpTransition(tester);
    expect(tester.takeException(), isNull);
    expect(find.text('Alert history'), findsOneWidget);
    expect(find.text('Physical Threat'), findsOneWidget);
    expect(find.text('Verbal Harassment'), findsOneWidget);
    expect(find.text('Ambiguous Context (Needs Review)'), findsOneWidget);

    // Severity filters (recessed track pinned at top of Tab 2)
    expect(find.text('ALL'), findsOneWidget);
    await tester.ensureVisible(find.text('WARNING').first);
    await tester.tap(find.text('WARNING').first);
    await pumpTransition(tester);
    expect(find.text('Ambiguous Context (Needs Review)'), findsOneWidget);
    expect(find.text('Verbal Harassment'), findsNothing);

    await tester.ensureVisible(find.text('ALL'));
    await tester.tap(find.text('ALL'));
    await pumpTransition(tester);

    // Open Incident Dossier slide-up sheet from Tab 2
    await tester.ensureVisible(find.textContaining('View alert').first);
    await tester.tap(find.textContaining('View alert').first);
    await pumpTransition(tester);
    expect(find.text('EVT-662014'), findsOneWidget);
    expect(find.text('Transcript'), findsOneWidget);
    expect(find.text('16kHz PCM • SPEEX VAD'), findsOneWidget);
    expect(find.text('Export incident report'), findsOneWidget);
    expect(tester.takeException(), isNull);

    // Close Dossier Sheet
    await tester.tap(find.byIcon(Icons.close_rounded).last);
    await pumpTransition(tester);

    // Top-right settings gear jumps directly to Tab 3 (Network)
    await tester.tap(find.byIcon(Icons.settings_outlined));
    await pumpTransition(tester);
    expect(tester.takeException(), isNull);
    expect(find.text('Set up SecureLink'), findsOneWidget);
    expect(find.text('Scan dashboard QR code'), findsOneWidget);
    expect(find.text('OR CONNECT MANUALLY'), findsOneWidget);
    expect(find.text('Find nearby badge'), findsOneWidget);
    expect(find.text('Wi-Fi network name'), findsOneWidget);
    expect(find.text('Wi-Fi Password'), findsOneWidget);
    expect(find.text('Dashboard address'), findsOneWidget);
    expect(find.text('Send Wi-Fi settings'), findsOneWidget);
    expect(find.text('Advanced & recovery'), findsOneWidget);
    expect(find.text('Reset badge Wi-Fi'), findsNothing);

    // Return to Tab 1 (Monitor) via bottom nav, then jump via Switch Pin Wi-Fi
    await tester.tap(find.text('Home'));
    await pumpTransition(tester);
    expect(find.text('Latest alert'), findsOneWidget);
    await tester.tap(find.text('Switch Pin Wi-Fi'));
    await pumpTransition(tester);
    expect(find.text('Find nearby badge'), findsOneWidget);
    expect(find.text('Send Wi-Fi settings'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('LiveMonitorScreen shows coherent OFFLINE BUFFERING and Standby cards at 360x800, then WI-FI TUNNEL when connected', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(() {
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
    });

    await tester.pumpWidget(wrapForCompactPhone(LiveMonitorScreen(service: service)));
    await pumpTransition(tester);

    // Offline server state must be coherent (OFFLINE BUFFERING, never LISTENING)
    expect(tester.takeException(), isNull);
    expect(find.text('OFFLINE'), findsWidgets);
    expect(find.text('DASHBOARD OFFLINE'), findsOneWidget);
    expect(find.text('LISTENING'), findsNothing);
    expect(find.text('CENTRAL OFFLINE'), findsOneWidget);
    expect(find.text('View All (0) →'), findsOneWidget);
    expect(find.text('Dashboard unavailable'), findsOneWidget);
    expect(find.text('Central Server'), findsOneWidget);
    expect(find.text('Local LittleFS'), findsOneWidget);
    expect(find.text('OV3660 Camera'), findsOneWidget);

    // Check Incidents tab empty standby card readiness steps
    await tester.tap(find.text('Alerts'));
    await pumpTransition(tester);
    expect(find.text('Pin Hardware'), findsOneWidget);
    expect(find.text('AI Context Engine'), findsOneWidget);
    expect(find.text('Dossier Archive'), findsOneWidget);
    await tester.tap(find.text('Home'));
    await pumpTransition(tester);

    // Connect via Cloudflare Tunnel with empty incident feed -> Armed Standby & WI-FI TUNNEL
    service.setCloudTunnelUrl('https://demo-defense.trycloudflare.com', enable: true);
    service.handleServerMessageForTest({
      'event_type': 'mobile_sync_init',
      'cs_id': 'CS-CAMPUS-01',
      'pin_muted_states': {'PIN-F360': false},
      'devices': [
        {
          'id': 'PIN-F360',
          'online': true,
          'direct_online': true,
          'connection_source': 'ESP32_DIRECT',
          'state': 'VAD ARMED',
          'muted': false,
          'battery': -1,
        },
      ],
      'recent_incidents': <dynamic>[],
    });
    await pumpTransition(tester);

    expect(tester.takeException(), isNull);
    expect(find.text('Dashboard connected'), findsOneWidget);
    expect(find.textContaining('App hub: remote'), findsOneWidget);
    expect(find.text('LISTENING'), findsOneWidget);
    expect(find.text('No alerts to show'), findsOneWidget);
  });

  testWidgets('LiveMonitorScreen supports offline BLE pairing, mute/unmute, and Network tab control while Trusted Contact stays locked', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(() {
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
    });

    final ble = BleProvisioningService();
    bool? lastBleMuteCommand;
    ble.setConnectedPinForTest(
      state: BlePinState(
        deviceId: 'PIN-F360',
        muted: false,
        offlineMode: true,
        recording: false,
        wifiConnected: false,
        batteryPct: 82,
        offlineFiles: 2,
        updatedAt: DateTime.now(),
      ),
      onSetMuted: (muted) async {
        lastBleMuteCommand = muted;
        return true;
      },
    );

    await tester.pumpWidget(wrapForCompactPhone(LiveMonitorScreen(service: service)));
    await pumpTransition(tester);

    expect(tester.takeException(), isNull);
    expect(find.text('Dashboard offline'), findsOneWidget);
    expect(find.text('PIN-F360 • BLUETOOTH CONNECTED'), findsOneWidget);
    expect(find.text('HUB STATUS UNKNOWN'), findsOneWidget);
    expect(find.text('82%'), findsOneWidget);
    expect(find.textContaining('BLE connected • Wi-Fi unknown • App hub: disconnected'), findsOneWidget);
    expect(find.text('MUTE PIN MIC'), findsOneWidget);

    // Mute over BLE while server is offline
    await tester.tap(find.text('MUTE PIN MIC'));
    await pumpTransition(tester);
    expect(lastBleMuteCommand, isTrue);
    expect(ble.isConnectedPinMuted, isTrue);
    expect(find.text('MIC MUTED'), findsOneWidget);
    expect(find.text('MIC MUTED • TAP TO UNMUTE'), findsOneWidget);

    // Unmute over BLE while server is offline
    await tester.tap(find.text('MIC MUTED • TAP TO UNMUTE'));
    await pumpTransition(tester);
    expect(lastBleMuteCommand, isFalse);
    expect(ble.isConnectedPinMuted, isFalse);
    expect(find.text('HUB STATUS UNKNOWN'), findsOneWidget);

    // Jump to Network tab and inspect Connected BLE Pin Control Card
    await tester.tap(find.byIcon(Icons.settings_outlined));
    await pumpTransition(tester);
    expect(tester.takeException(), isNull);
    expect(find.text('BLE CONNECTED'), findsOneWidget);
    expect(find.text('OFFLINE MODE ACTIVE'), findsOneWidget);
    expect(find.text('Mute Pin Mic'), findsOneWidget);
    expect(find.text('Disconnect'), findsOneWidget);
    expect(find.text('Send Wi-Fi settings'), findsOneWidget);
    expect(find.text('Advanced & recovery'), findsOneWidget);
    expect(find.text('Reset badge Wi-Fi'), findsNothing);

    // Toggle BLE mute from Network tab control card
    await tester.ensureVisible(find.text('Mute Pin Mic'));
    await tester.tap(find.text('Mute Pin Mic'));
    await pumpTransition(tester);
    expect(lastBleMuteCommand, isTrue);
    expect(find.text('Unmute Pin Mic'), findsOneWidget);

    // Switch to Trusted Contact -> hardware mute & Wi-Fi controls become locked
    await service.addProtectedProfile(
      name: 'Trusted Aunt',
      category: 'Family',
      role: 'Trusted Contact',
      pinId: 'PIN-F360',
      serverUrl: '',
      makeActive: true,
    );
    await pumpTransition(tester);
    expect(
      find.textContaining('View-Only • Trusted Contact'),
      findsWidgets,
    );

    final ElevatedButton muteBtnInNetwork = tester.widget(
      find.widgetWithText(ElevatedButton, 'Unmute Pin Mic'),
    );
    expect(muteBtnInNetwork.onPressed, isNull);
    final ElevatedButton deployBtn = tester.widget(
      find.widgetWithText(ElevatedButton, 'Send Wi-Fi settings'),
    );
    expect(deployBtn.onPressed, isNull);

    await tester.tap(find.text('Home'));
    await pumpTransition(tester);
    expect(find.text('HARDWARE LOCKED'), findsOneWidget);
  });
}
