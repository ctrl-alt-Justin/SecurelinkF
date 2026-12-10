import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_blue_plus/flutter_blue_plus.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:shared_preferences/shared_preferences.dart';

class DiscoveredBlePin {
  final BluetoothDevice device;
  final String id;
  final String name;
  final int rssi;

  const DiscoveredBlePin({
    required this.device,
    required this.id,
    required this.name,
    required this.rssi,
  });

  String get shortPinId {
    if (name.toUpperCase().startsWith('SECURELINK-')) {
      final suffix = name.substring('SECURELINK-'.length).toUpperCase();
      return suffix.startsWith('PIN-') ? suffix : 'PIN-$suffix';
    }
    final clean = id.replaceAll(':', '').toUpperCase();
    return clean.length >= 4
        ? 'PIN-${clean.substring(clean.length - 4)}'
        : 'PIN-$clean';
  }
}

enum BleProvisionStage {
  idle,
  requestingPermissions,
  scanning,
  connecting,
  sendingWifi,
  joiningWifi,
  connected,
  failed,
  resetting,
}

class BlePinState {
  final String deviceId;
  final bool muted;
  final bool offlineMode;
  final bool recording;
  final bool wifiConnected;
  final String wifiSsid;
  final String ipAddress;
  final bool serverOnline;
  final int batteryPct;
  final int offlineFiles;
  final DateTime updatedAt;

  const BlePinState({
    required this.deviceId,
    this.muted = false,
    this.offlineMode = true,
    this.recording = false,
    this.wifiConnected = false,
    this.wifiSsid = '',
    this.ipAddress = '',
    this.serverOnline = false,
    this.batteryPct = -1,
    this.offlineFiles = 0,
    required this.updatedAt,
  });

  static bool _asBool(dynamic v, {bool fallback = false}) {
    if (v is bool) return v;
    if (v is num) return v != 0;
    if (v is String) {
      final lower = v.trim().toLowerCase();
      if (lower == 'true' || lower == '1' || lower == 'yes') return true;
      if (lower == 'false' || lower == '0' || lower == 'no') return false;
    }
    return fallback;
  }

  static int _asInt(dynamic v, {int fallback = 0}) {
    if (v is int) return v;
    if (v is num) return v.toInt();
    if (v is String) return int.tryParse(v.trim()) ?? fallback;
    return fallback;
  }

  static BlePinState? tryParseJsonStatus(String raw) {
    final trimmed = raw.trim();
    if (!trimmed.startsWith('{') || !trimmed.endsWith('}')) return null;
    try {
      final decoded = jsonDecode(trimmed);
      if (decoded is! Map<String, dynamic>) return null;
      final hasDeviceId = decoded.containsKey('device_id');
      final hasStateFlags =
          decoded.containsKey('muted') || decoded.containsKey('offline_mode');
      if (!hasDeviceId && !hasStateFlags) return null;

      final deviceId = (decoded['device_id']?.toString() ?? '')
          .trim()
          .toUpperCase();
      final ssid = (decoded['ssid']?.toString() ?? '').trim();
      final ip = (decoded['ip']?.toString() ?? '').trim();
      final wifiConn = _asBool(decoded['wifi_connected'], fallback: ip.isNotEmpty);
      final serverOnline = _asBool(decoded['server_online']);
      final offlineMode = _asBool(
        decoded['offline_mode'],
        fallback: !serverOnline,
      );

      return BlePinState(
        deviceId: deviceId.isNotEmpty ? deviceId : 'PIN-BLE',
        muted: _asBool(decoded['muted']),
        offlineMode: offlineMode,
        recording: _asBool(decoded['recording']),
        wifiConnected: wifiConn,
        wifiSsid: ssid,
        ipAddress: ip,
        serverOnline: serverOnline,
        batteryPct: _asInt(decoded['battery'], fallback: -1),
        offlineFiles: _asInt(decoded['offline_files'], fallback: 0),
        updatedAt: DateTime.now(),
      );
    } catch (_) {
      return null;
    }
  }

  BlePinState copyWith({
    String? deviceId,
    bool? muted,
    bool? offlineMode,
    bool? recording,
    bool? wifiConnected,
    String? wifiSsid,
    String? ipAddress,
    bool? serverOnline,
    int? batteryPct,
    int? offlineFiles,
    DateTime? updatedAt,
  }) {
    return BlePinState(
      deviceId: deviceId ?? this.deviceId,
      muted: muted ?? this.muted,
      offlineMode: offlineMode ?? this.offlineMode,
      recording: recording ?? this.recording,
      wifiConnected: wifiConnected ?? this.wifiConnected,
      wifiSsid: wifiSsid ?? this.wifiSsid,
      ipAddress: ipAddress ?? this.ipAddress,
      serverOnline: serverOnline ?? this.serverOnline,
      batteryPct: batteryPct ?? this.batteryPct,
      offlineFiles: offlineFiles ?? this.offlineFiles,
      updatedAt: updatedAt ?? this.updatedAt,
    );
  }
}

class BleProvisionStatus {
  final BleProvisionStage stage;
  final String rawStatus;
  final String message;
  final String? connectedIp;
  final bool isError;
  final bool isWifiTimeout;

  const BleProvisionStatus({
    required this.stage,
    required this.rawStatus,
    required this.message,
    this.connectedIp,
    this.isError = false,
    this.isWifiTimeout = false,
  });

  factory BleProvisionStatus.idle() => const BleProvisionStatus(
    stage: BleProvisionStage.idle,
    rawStatus: 'IDLE',
    message: 'Tap "Scan for Nearby Pin (Bluetooth)" to connect.',
  );
}

class BleProvisioningService extends ChangeNotifier {
  static final BleProvisioningService _instance =
      BleProvisioningService._internal();
  factory BleProvisioningService() => _instance;
  BleProvisioningService._internal();

  static const String serviceUuid = '4fafc201-1fb5-459e-8fcc-c5c9c331914b';
  static const String configCharUuid = 'beb5483e-36e1-4688-b7f5-ea07361b26a8';
  static const String statusCharUuid = 'beb5483e-36e1-4688-b7f5-ea07361b26a9';
  static const String namePrefix = 'SecureLink-';
  static const String wifiTimeoutHint =
      'Could not join Wi-Fi. Check the password and ensure the network is 2.4 GHz (not 5 GHz or a browser-login portal).';
  static const MethodChannel _keepAliveChannel = MethodChannel(
    'securelink/ble_keepalive',
  );
  static const String _prefSavedPinId = 'ble_saved_pin_id';
  static const String _prefSavedPinName = 'ble_saved_pin_name';
  static const String _prefAutoReconnect = 'ble_auto_reconnect';
  static const List<int> _reconnectBackoffSeconds = <int>[2, 4, 8, 15];

  final StreamController<BleProvisionStatus> _statusController =
      StreamController<BleProvisionStatus>.broadcast();
  Stream<BleProvisionStatus> get statusStream => _statusController.stream;

  BleProvisionStatus _status = BleProvisionStatus.idle();
  BleProvisionStatus get status => _status;

  List<DiscoveredBlePin> _discoveredPins = <DiscoveredBlePin>[];
  List<DiscoveredBlePin> get discoveredPins =>
      List<DiscoveredBlePin>.unmodifiable(_discoveredPins);

  bool _isScanning = false;
  bool get isScanning => _isScanning;

  bool _isBusy = false;
  bool get isBusy => _isBusy;

  bool _useFineLocationForScan = false;
  Completer<void>? _scanWaitCompleter;
  Timer? _scanTimeoutTimer;

  // Persistent BLE session & direct pin control state
  DiscoveredBlePin? _connectedPin;
  BlePinState? _connectedPinState;
  bool _isPinConnected = false;
  bool _isControlBusy = false;
  BluetoothCharacteristic? _activeConfigChar;
  BluetoothCharacteristic? _activeStatusChar;
  int _activeMtu = 23;
  StreamSubscription<List<int>>? _activeStatusSub;
  StreamSubscription<BluetoothConnectionState>? _activeConnSub;
  String _statusJsonAccum = '';
  String? _lastControlError;
  void Function(BleProvisionStatus)? _pendingProvisionListener;
  void Function(BlePinState)? _pendingStateListener;
  void Function(BleProvisionStatus)? _pendingControlErrorListener;
  bool _pendingWriteDispatched = false;
  bool _pendingSawWifiConnecting = false;
  String? _savedBlePinId;
  String? _savedBlePinName;
  bool _autoReconnectEnabled = false;
  bool _isAutoReconnecting = false;
  Timer? _autoReconnectTimer;
  int _reconnectAttempt = 0;
  bool Function()? _shouldSkipAutoReconnect;
  Future<bool> Function(bool muted)? _testMuteHandler;
  Future<bool> Function()? _testStatusHandler;

  DiscoveredBlePin? get connectedPin => _connectedPin;
  BlePinState? get connectedPinState => _connectedPinState;
  bool get isPinConnected => _isPinConnected;
  bool get isConnectedPinMuted => _connectedPinState?.muted ?? false;
  String? get connectedPinId =>
      _connectedPinState?.deviceId ?? _connectedPin?.shortPinId;
  bool get isControlBusy => _isControlBusy;
  String? get lastControlError => _lastControlError;
  String? get savedBlePinId => _savedBlePinId;
  String? get savedBlePinName => _savedBlePinName;
  bool get hasSavedBlePin =>
      _autoReconnectEnabled && (_savedBlePinId?.isNotEmpty ?? false);
  bool get isAutoReconnecting => _isAutoReconnecting;

  Future<void> init({bool Function()? shouldSkipAutoReconnect}) async {
    _shouldSkipAutoReconnect = shouldSkipAutoReconnect;
    try {
      final prefs = await SharedPreferences.getInstance();
      final savedId = prefs.getString(_prefSavedPinId)?.trim();
      final savedName = prefs.getString(_prefSavedPinName)?.trim();
      final autoRec = prefs.getBool(_prefAutoReconnect) ?? false;
      _savedBlePinId = (savedId != null && savedId.isNotEmpty) ? savedId : null;
      _savedBlePinName =
          (savedName != null && savedName.isNotEmpty) ? savedName : null;
      _autoReconnectEnabled = autoRec && _savedBlePinId != null;
      notifyListeners();
    } catch (_) {}
  }

  Future<void> _saveLastConnectedPin(DiscoveredBlePin pin) async {
    _savedBlePinId = pin.id;
    _savedBlePinName = pin.name;
    _autoReconnectEnabled = true;
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_prefSavedPinId, pin.id);
      await prefs.setString(_prefSavedPinName, pin.name);
      await prefs.setBool(_prefAutoReconnect, true);
    } catch (_) {}
  }

  Future<void> _clearSavedPin() async {
    _savedBlePinId = null;
    _savedBlePinName = null;
    _autoReconnectEnabled = false;
    _reconnectAttempt = 0;
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.remove(_prefSavedPinId);
      await prefs.remove(_prefSavedPinName);
      await prefs.remove(_prefAutoReconnect);
    } catch (_) {}
  }

  Future<void> _startAndroidKeepAlive(String pinName) async {
    if (kIsWeb || !Platform.isAndroid) return;
    try {
      await _keepAliveChannel.invokeMethod<dynamic>('start', <String, dynamic>{
        'pinName': pinName,
      });
    } catch (_) {}
  }

  Future<void> _stopAndroidKeepAlive() async {
    if (kIsWeb || !Platform.isAndroid) return;
    try {
      await _keepAliveChannel.invokeMethod<dynamic>('stop');
    } catch (_) {}
  }

  Future<bool> moveAppToBackground() async {
    if (kIsWeb || !Platform.isAndroid) return false;
    try {
      final moved = await _keepAliveChannel.invokeMethod<bool>(
        'moveToBackground',
      );
      return moved ?? false;
    } catch (_) {
      return false;
    }
  }

  void _emit(BleProvisionStatus next) {
    _status = next;
    _statusController.add(next);
    notifyListeners();
  }

  void clearDiscoveredPins() {
    _discoveredPins = <DiscoveredBlePin>[];
    notifyListeners();
  }

  @visibleForTesting
  void setConnectedPinForTest({
    required BlePinState state,
    String? bleName,
    String? bleId,
    Future<bool> Function(bool muted)? onSetMuted,
    Future<bool> Function()? onRequestStatus,
  }) {
    final pinId = state.deviceId.trim().toUpperCase();
    final suffix = pinId.startsWith('PIN-') ? pinId.substring(4) : pinId;
    final resolvedId = bleId ?? 'AA:BB:CC:DD:EE:FF';
    final resolvedName = bleName ?? 'SecureLink-$suffix';
    _connectedPin = DiscoveredBlePin(
      device: BluetoothDevice.fromId(resolvedId),
      id: resolvedId,
      name: resolvedName,
      rssi: -55,
    );
    _connectedPinState = state;
    _isPinConnected = true;
    _isControlBusy = false;
    _testMuteHandler = onSetMuted;
    _testStatusHandler = onRequestStatus;
    _status = BleProvisionStatus(
      stage: BleProvisionStage.connected,
      rawStatus: 'BLE_CONNECTED',
      message: state.muted
          ? 'BLE Connected • Mic Muted (Offline Mode)'
          : 'BLE Connected • Offline Mode Active',
      connectedIp: state.ipAddress.isNotEmpty ? state.ipAddress : null,
    );
    notifyListeners();
  }

  @visibleForTesting
  void resetForTest() {
    _scanTimeoutTimer?.cancel();
    _scanTimeoutTimer = null;
    if (_scanWaitCompleter != null && !_scanWaitCompleter!.isCompleted) {
      _scanWaitCompleter!.complete();
    }
    _scanWaitCompleter = null;
    _activeStatusSub?.cancel();
    _activeStatusSub = null;
    _activeConnSub?.cancel();
    _activeConnSub = null;
    _connectedPin = null;
    _connectedPinState = null;
    _isPinConnected = false;
    _isControlBusy = false;
    _activeConfigChar = null;
    _activeStatusChar = null;
    _activeMtu = 23;
    _statusJsonAccum = '';
    _lastControlError = null;
    _pendingProvisionListener = null;
    _pendingStateListener = null;
    _pendingControlErrorListener = null;
    _pendingWriteDispatched = false;
    _pendingSawWifiConnecting = false;
    _autoReconnectTimer?.cancel();
    _autoReconnectTimer = null;
    _savedBlePinId = null;
    _savedBlePinName = null;
    _autoReconnectEnabled = false;
    _isAutoReconnecting = false;
    _reconnectAttempt = 0;
    _shouldSkipAutoReconnect = null;
    _testMuteHandler = null;
    _testStatusHandler = null;
    _discoveredPins = <DiscoveredBlePin>[];
    _isScanning = false;
    _isBusy = false;
    _useFineLocationForScan = false;
    _status = BleProvisionStatus.idle();
    notifyListeners();
  }

  static List<List<int>> splitIntoMtuChunks(List<int> bytes, int negotiatedMtu) {
    final int chunkSize = math.max(20, negotiatedMtu - 3);
    if (bytes.length <= chunkSize) {
      return <List<int>>[bytes];
    }
    final List<List<int>> chunks = <List<int>>[];
    for (int i = 0; i < bytes.length; i += chunkSize) {
      final int end = math.min(i + chunkSize, bytes.length);
      chunks.add(bytes.sublist(i, end));
    }
    return chunks;
  }

  static String normalizeUuid(String uuid) =>
      uuid.toLowerCase().trim().replaceAll('-', '');

  static bool matchesScanAdvert({
    required String advName,
    String devAdvName = '',
    required String platformName,
    required Iterable<String> serviceUuids,
  }) {
    final bestName = advName.trim().isNotEmpty
        ? advName.trim()
        : (devAdvName.trim().isNotEmpty
              ? devAdvName.trim()
              : platformName.trim());
    final matchesName =
        bestName.toLowerCase().startsWith(namePrefix.toLowerCase());
    final normalizedTarget = normalizeUuid(serviceUuid);
    final matchesUuid = serviceUuids.any(
      (u) => normalizeUuid(u) == normalizedTarget,
    );
    return matchesName || matchesUuid;
  }

  static bool _uuidMatches(Guid guid, String target) {
    final normalizedTarget = normalizeUuid(target);
    return normalizeUuid(guid.str128) == normalizedTarget ||
        normalizeUuid(guid.str) == normalizedTarget;
  }

  static BleProvisionStatus parseStatusPayload(String raw) {
    final clean = raw.trim();
    if (clean.startsWith('{')) {
      final parsedState = BlePinState.tryParseJsonStatus(clean);
      if (parsedState != null) {
        return BleProvisionStatus(
          stage: BleProvisionStage.connected,
          rawStatus: 'BLE_STATUS',
          message: parsedState.muted
              ? 'BLE Connected • Mic Muted (Offline Mode)'
              : 'BLE Connected • Offline Mode Active',
          connectedIp:
              parsedState.ipAddress.isNotEmpty ? parsedState.ipAddress : null,
        );
      }
    }
    final upper = clean.toUpperCase();

    if (upper == 'READY') {
      return BleProvisionStatus(
        stage: BleProvisionStage.connecting,
        rawStatus: clean,
        message: 'Pin ready for Wi-Fi credentials.',
      );
    }
    if (upper == 'SAVED') {
      return BleProvisionStatus(
        stage: BleProvisionStage.sendingWifi,
        rawStatus: clean,
        message: 'Sending Wi-Fi',
      );
    }
    if (upper == 'CONNECTING') {
      return BleProvisionStatus(
        stage: BleProvisionStage.joiningWifi,
        rawStatus: clean,
        message: 'Pin Joining Wi-Fi',
      );
    }
    if (upper.startsWith('CONNECTED:')) {
      final ip = clean.substring('CONNECTED:'.length).trim();
      return BleProvisionStatus(
        stage: BleProvisionStage.connected,
        rawStatus: clean,
        message: ip.isNotEmpty ? 'Connected! ($ip)' : 'Connected!',
        connectedIp: ip,
      );
    }
    if (upper == 'CONNECTED') {
      return const BleProvisionStatus(
        stage: BleProvisionStage.connected,
        rawStatus: 'CONNECTED',
        message: 'Connected!',
      );
    }
    if (upper.startsWith('FAILED:')) {
      final reason = clean.substring('FAILED:'.length).trim().toUpperCase();
      final bool isTimeout = reason == 'WIFI_TIMEOUT';
      return BleProvisionStatus(
        stage: BleProvisionStage.failed,
        rawStatus: clean,
        message: isTimeout ? wifiTimeoutHint : 'Provisioning failed ($reason).',
        isError: true,
        isWifiTimeout: isTimeout,
      );
    }
    return BleProvisionStatus(
      stage: BleProvisionStage.joiningWifi,
      rawStatus: clean,
      message: clean,
    );
  }

  Future<bool> ensureBluetoothReady() async {
    _emit(
      const BleProvisionStatus(
        stage: BleProvisionStage.requestingPermissions,
        rawStatus: 'PERMISSIONS',
        message: 'Checking Bluetooth permissions...',
      ),
    );

    if (Platform.isAndroid) {
      final scanStatus = await Permission.bluetoothScan.request();
      final connectStatus = await Permission.bluetoothConnect.request();
      final bool modernGranted =
          scanStatus.isGranted && connectStatus.isGranted;

      if (modernGranted) {
        _useFineLocationForScan = false;
      } else {
        // Android <= 11 (API <= 30) uses ACCESS_FINE_LOCATION for BLE scanning instead of BLUETOOTH_SCAN
        final locationStatus = await Permission.locationWhenInUse.request();
        if (locationStatus.isGranted) {
          _useFineLocationForScan = true;
        } else {
          final permanentlyDenied =
              scanStatus.isPermanentlyDenied ||
              connectStatus.isPermanentlyDenied ||
              locationStatus.isPermanentlyDenied;
          _emit(
            BleProvisionStatus(
              stage: BleProvisionStage.failed,
              rawStatus: permanentlyDenied
                  ? 'PERMISSION_DENIED'
                  : 'PERMISSION_REQUIRED',
              message: permanentlyDenied
                  ? 'Bluetooth permission permanently denied. Enable Nearby Devices (or Location on Android 11) in Settings.'
                  : 'Bluetooth (Nearby Devices) permission is required to scan for pins.',
              isError: true,
            ),
          );
          return false;
        }
      }
    }

    try {
      final adapterState = await FlutterBluePlus.adapterState.first.timeout(
        const Duration(seconds: 3),
      );
      if (adapterState != BluetoothAdapterState.on) {
        if (Platform.isAndroid) {
          await FlutterBluePlus.turnOn();
        }
        final afterTurnOn = await FlutterBluePlus.adapterState
            .where((s) => s == BluetoothAdapterState.on)
            .first
            .timeout(const Duration(seconds: 6));
        if (afterTurnOn != BluetoothAdapterState.on) {
          return false;
        }
      }
    } catch (_) {
      _emit(
        const BleProvisionStatus(
          stage: BleProvisionStage.failed,
          rawStatus: 'BLUETOOTH_OFF',
          message: 'Please turn on Bluetooth to scan for nearby pins.',
          isError: true,
        ),
      );
      return false;
    }
    return true;
  }

  Future<List<DiscoveredBlePin>> scanForNearbyPins({
    Duration timeout = const Duration(seconds: 10),
  }) async {
    if (_isScanning) {
      await stopScan();
    }

    final ready = await ensureBluetoothReady();
    if (!ready) {
      return _discoveredPins;
    }

    _isScanning = true;
    _discoveredPins = <DiscoveredBlePin>[];
    _emit(
      const BleProvisionStatus(
        stage: BleProvisionStage.scanning,
        rawStatus: 'SCANNING',
        message: 'Scanning for nearby SecureLink pins...',
      ),
    );

    StreamSubscription<List<ScanResult>>? scanSub;
    try {
      scanSub = FlutterBluePlus.scanResults.listen((results) {
        final Map<String, DiscoveredBlePin> byId = <String, DiscoveredBlePin>{};
        for (final r in results) {
          final advName = r.advertisementData.advName.trim();
          final devAdvName = r.device.advName.trim();
          final devName = r.device.platformName.trim();
          final bestName = advName.isNotEmpty
              ? advName
              : (devAdvName.isNotEmpty ? devAdvName : devName);
          final uuidStrings = r.advertisementData.serviceUuids.expand(
            (u) => <String>[u.str128, u.str],
          );
          if (!matchesScanAdvert(
            advName: advName,
            devAdvName: devAdvName,
            platformName: devName,
            serviceUuids: uuidStrings,
          )) {
            continue;
          }
          final id = r.device.remoteId.str;
          final cleanId = id.replaceAll(':', '').toUpperCase();
          final fallbackName = cleanId.length >= 4
              ? '$namePrefix${cleanId.substring(cleanId.length - 4)}'
              : '$namePrefix$cleanId';
          byId[id] = DiscoveredBlePin(
            device: r.device,
            id: id,
            name: bestName.isNotEmpty ? bestName : fallbackName,
            rssi: r.rssi,
          );
        }
        final list = byId.values.toList()
          ..sort((a, b) => b.rssi.compareTo(a.rssi));
        _discoveredPins = list;
        notifyListeners();
      });

      final Completer<void> waitCompleter = Completer<void>();
      _scanWaitCompleter = waitCompleter;
      _scanTimeoutTimer?.cancel();
      _scanTimeoutTimer = Timer(timeout, () {
        if (!waitCompleter.isCompleted) {
          waitCompleter.complete();
        }
      });

      await FlutterBluePlus.startScan(
        timeout: timeout,
        androidScanMode: AndroidScanMode.lowLatency,
        androidUsesFineLocation: _useFineLocationForScan,
      );
      await waitCompleter.future;
      await FlutterBluePlus.stopScan();
    } catch (e) {
      _emit(
        BleProvisionStatus(
          stage: BleProvisionStage.failed,
          rawStatus: 'SCAN_ERROR',
          message: 'Bluetooth scan failed: $e',
          isError: true,
        ),
      );
    } finally {
      _scanTimeoutTimer?.cancel();
      _scanTimeoutTimer = null;
      _scanWaitCompleter = null;
      await scanSub?.cancel();
      _isScanning = false;
      if (_status.stage == BleProvisionStage.scanning) {
        _emit(
          BleProvisionStatus(
            stage: BleProvisionStage.idle,
            rawStatus: 'SCAN_COMPLETE',
            message: _discoveredPins.isEmpty
                ? 'No nearby pins found. Ensure the pin is powered on and awaiting Wi-Fi setup.'
                : 'Found ${_discoveredPins.length} pin(s). Select one below.',
          ),
        );
      } else {
        notifyListeners();
      }
    }
    return _discoveredPins;
  }

  Future<void> stopScan() async {
    _scanTimeoutTimer?.cancel();
    _scanTimeoutTimer = null;
    if (_scanWaitCompleter != null && !_scanWaitCompleter!.isCompleted) {
      _scanWaitCompleter!.complete();
    }
    try {
      await FlutterBluePlus.stopScan();
    } catch (_) {}
    _isScanning = false;
    notifyListeners();
  }

  Future<
    ({
      BluetoothCharacteristic config,
      BluetoothCharacteristic status,
      int mtu,
    })
  >
  _connectAndDiscover(BluetoothDevice device) async {
    if (!device.isConnected) {
      await device.connect(
        license: License.nonprofit,
        timeout: const Duration(seconds: 12),
        autoConnect: false,
      );
    }

    int negotiatedMtu = 23;
    if (Platform.isAndroid) {
      try {
        negotiatedMtu = await device.requestMtu(512);
      } catch (e) {
        debugPrint('[BLE-PROV] MTU 512 request notice: $e');
      }
    } else {
      try {
        final int currentMtu = device.mtuNow;
        if (currentMtu >= 23) {
          negotiatedMtu = currentMtu;
        }
      } catch (_) {}
    }

    final services = await device.discoverServices();
    BluetoothCharacteristic? configChar;
    BluetoothCharacteristic? statusChar;

    for (final s in services) {
      if (_uuidMatches(s.uuid, serviceUuid)) {
        for (final c in s.characteristics) {
          if (_uuidMatches(c.uuid, configCharUuid)) configChar = c;
          if (_uuidMatches(c.uuid, statusCharUuid)) statusChar = c;
        }
      }
    }

    if (configChar == null || statusChar == null) {
      throw Exception(
        'BLE Wi-Fi provisioning characteristics not found on ${device.remoteId.str}.',
      );
    }

    return (config: configChar, status: statusChar, mtu: negotiatedMtu);
  }

  Future<void> _writeConfigJson(
    BluetoothCharacteristic configChar,
    String jsonPayload,
    int negotiatedMtu,
  ) async {
    final bool useWithoutResponse = configChar.properties.write == false;
    final List<List<int>> chunks = splitIntoMtuChunks(
      utf8.encode(jsonPayload),
      negotiatedMtu,
    );
    for (int i = 0; i < chunks.length; i++) {
      await configChar.write(
        chunks[i],
        withoutResponse: useWithoutResponse,
      );
      if (i + 1 < chunks.length) {
        await Future<void>.delayed(const Duration(milliseconds: 25));
      }
    }
  }

  @visibleForTesting
  void handleIncomingStatusBytesForTest(List<int> bytes) {
    _handleIncomingStatusBytes(bytes);
  }

  void _handleIncomingStatusBytes(List<int> bytes) {
    if (bytes.isEmpty) return;
    final rawChunk = utf8.decode(bytes, allowMalformed: true);
    final trimmed = rawChunk.trim();
    if (trimmed.isEmpty) return;

    final upper = trimmed.toUpperCase();
    final bool isKnownPlainText =
        upper == 'READY' ||
        upper == 'SAVED' ||
        upper == 'CONNECTING' ||
        upper == 'CONNECTED' ||
        upper.startsWith('CONNECTED:') ||
        upper.startsWith('FAILED:');

    // Clear stale partial JSON if a plain-text status (e.g. FAILED:EMPTY_SSID) arrives
    if (isKnownPlainText) {
      _statusJsonAccum = '';
    } else if (trimmed.startsWith('{') || _statusJsonAccum.isNotEmpty) {
      if (trimmed.startsWith('{')) {
        _statusJsonAccum = rawChunk.trimLeft();
      } else {
        _statusJsonAccum += rawChunk;
      }
      if (_statusJsonAccum.length > 2048) {
        _statusJsonAccum = '';
      } else {
        final jsonState = BlePinState.tryParseJsonStatus(_statusJsonAccum);
        if (jsonState != null) {
          _statusJsonAccum = '';
          _lastControlError = null;
          _connectedPinState = jsonState;
          _pendingStateListener?.call(jsonState);
          notifyListeners();
          return;
        }
        if (!_statusJsonAccum.trimRight().endsWith('}')) {
          return;
        }
        _statusJsonAccum = '';
      }
    }

    final parsed = parseStatusPayload(trimmed);
    if (parsed.stage == BleProvisionStage.sendingWifi ||
        parsed.stage == BleProvisionStage.joiningWifi) {
      _pendingSawWifiConnecting = true;
    }
    _emit(parsed);
    _pendingProvisionListener?.call(parsed);
    if (parsed.rawStatus.toUpperCase() == 'FAILED:EMPTY_SSID') {
      _pendingControlErrorListener?.call(parsed);
    }
  }

  Future<BlePinState?> _readStatusCharacteristic() async {
    if (!_isPinConnected || _activeStatusChar == null) return null;
    try {
      final bytes = await _activeStatusChar!.read().timeout(
        const Duration(seconds: 2),
      );
      if (bytes.isEmpty) return null;
      final text = utf8.decode(bytes, allowMalformed: true).trim();
      if (text.isEmpty) return null;
      if (text.toUpperCase() == 'FAILED:EMPTY_SSID') {
        _lastControlError =
            'Pin firmware does not support BLE mute yet (received FAILED:EMPTY_SSID). Flash the updated esp32code.txt to the pin.';
        notifyListeners();
        return null;
      }
      final parsed = BlePinState.tryParseJsonStatus(text);
      if (parsed != null) {
        _statusJsonAccum = '';
        _lastControlError = null;
        _connectedPinState = parsed;
        notifyListeners();
        return parsed;
      }
    } catch (e) {
      debugPrint('[BLE-CTRL] GATT status read fallback notice: $e');
    }
    return null;
  }

  void _clearSessionRefs() {
    _isPinConnected = false;
    _connectedPin = null;
    _connectedPinState = null;
    _activeConfigChar = null;
    _activeStatusChar = null;
    _activeMtu = 23;
    _statusJsonAccum = '';
    _lastControlError = null;
  }

  Future<bool> _establishSession(DiscoveredBlePin pin) async {
    final chars = await _connectAndDiscover(pin.device);
    _activeConfigChar = chars.config;
    _activeStatusChar = chars.status;
    _activeMtu = chars.mtu;
    _connectedPin = pin;
    _isPinConnected = true;
    _statusJsonAccum = '';
    _connectedPinState ??= BlePinState(
      deviceId: pin.shortPinId,
      offlineMode: true,
      updatedAt: DateTime.now(),
    );

    await _activeStatusSub?.cancel();
    await chars.status.setNotifyValue(true);
    _activeStatusSub =
        chars.status.onValueReceived.listen(_handleIncomingStatusBytes);

    await _activeConnSub?.cancel();
    _activeConnSub = pin.device.connectionState.listen((state) {
      if (state == BluetoothConnectionState.disconnected) {
        final pendingListener = _pendingProvisionListener;
        final pendingCtrlErr = _pendingControlErrorListener;
        final wrote = _pendingWriteDispatched;
        final sawWifi = _pendingSawWifiConnecting;
        _clearSessionRefs();
        _activeStatusSub?.cancel();
        _activeStatusSub = null;
        _activeConnSub?.cancel();
        _activeConnSub = null;
        unawaited(_stopAndroidKeepAlive());
        if (pendingCtrlErr != null) {
          pendingCtrlErr(
            const BleProvisionStatus(
              stage: BleProvisionStage.failed,
              rawStatus: 'DISCONNECTED',
              message:
                  'Bluetooth link disconnected before pin confirmed command.',
              isError: true,
            ),
          );
        }
        if (pendingListener != null) {
          Future<void>.delayed(const Duration(milliseconds: 250), () {
            final BleProvisionStatus earlyDone;
            if (wrote && sawWifi) {
              earlyDone = const BleProvisionStatus(
                stage: BleProvisionStage.connected,
                rawStatus: 'BLE_CLOSED_AFTER_HANDOFF',
                message:
                    'Wi-Fi credentials handed off; pin switched over to Wi-Fi.',
              );
            } else {
              earlyDone = const BleProvisionStatus(
                stage: BleProvisionStage.failed,
                rawStatus: 'DISCONNECTED',
                message:
                    'Pin disconnected from Bluetooth before confirming Wi-Fi setup.',
                isError: true,
              );
            }
            _emit(earlyDone);
            pendingListener(earlyDone);
          });
        } else {
          notifyListeners();
          _scheduleAutoReconnect();
        }
      }
    });

    notifyListeners();
    return true;
  }

  void _scheduleAutoReconnect() {
    if (!hasSavedBlePin || _isPinConnected || _isBusy) return;
    if (_shouldSkipAutoReconnect?.call() ?? false) return;
    if (_reconnectAttempt >= _reconnectBackoffSeconds.length) return;

    _autoReconnectTimer?.cancel();
    final delaySeconds = _reconnectBackoffSeconds[_reconnectAttempt];
    _reconnectAttempt++;
    _autoReconnectTimer = Timer(Duration(seconds: delaySeconds), () {
      unawaited(autoReconnectSavedPin(silent: true));
    });
  }

  Future<bool> autoReconnectSavedPin({bool silent = true}) async {
    if (_isPinConnected) {
      await requestPinStatus(timeout: const Duration(seconds: 2));
      return true;
    }
    if (_isAutoReconnecting || _isBusy || _isControlBusy || _isScanning) {
      return false;
    }
    if (!hasSavedBlePin) {
      return false;
    }
    if (_shouldSkipAutoReconnect?.call() ?? false) {
      return false;
    }

    if (!kIsWeb && Platform.isAndroid) {
      try {
        final connectGranted = await Permission.bluetoothConnect.isGranted;
        if (!connectGranted) return false;
      } catch (_) {
        return false;
      }
    }

    try {
      final adapterState = await FlutterBluePlus.adapterState.first.timeout(
        const Duration(seconds: 2),
      );
      if (adapterState != BluetoothAdapterState.on) {
        return false;
      }
    } catch (_) {
      return false;
    }

    final savedId = _savedBlePinId!;
    final savedName = (_savedBlePinName != null && _savedBlePinName!.isNotEmpty)
        ? _savedBlePinName!
        : 'SecureLink-Pin';

    _isAutoReconnecting = true;
    notifyListeners();
    try {
      BluetoothDevice targetDevice = BluetoothDevice.fromId(savedId);
      try {
        final alreadyConnected = FlutterBluePlus.connectedDevices;
        for (final dev in alreadyConnected) {
          if (dev.remoteId.str.toUpperCase() == savedId.toUpperCase()) {
            targetDevice = dev;
            break;
          }
        }
      } catch (_) {}

      final pin = DiscoveredBlePin(
        device: targetDevice,
        id: savedId,
        name: savedName,
        rssi: -55,
      );

      await _establishSession(pin);
      _reconnectAttempt = 0;
      _autoReconnectTimer?.cancel();
      await requestPinStatus(timeout: const Duration(seconds: 3));
      await _startAndroidKeepAlive(pin.name);

      final st = _connectedPinState;
      _emit(
        BleProvisionStatus(
          stage: BleProvisionStage.connected,
          rawStatus: 'BLE_RECONNECTED',
          message: (st != null && st.muted)
              ? 'BLE Reconnected to ${pin.name} • Mic Muted (Offline Mode)'
              : 'BLE Reconnected to ${pin.name} • Offline Control Active',
          connectedIp:
              (st != null && st.ipAddress.isNotEmpty) ? st.ipAddress : null,
        ),
      );
      return true;
    } catch (e) {
      debugPrint('[BLE-RECONNECT] Auto-reconnect notice: $e');
      await _activeStatusSub?.cancel();
      _activeStatusSub = null;
      await _activeConnSub?.cancel();
      _activeConnSub = null;
      _clearSessionRefs();
      await _stopAndroidKeepAlive();
      if (!silent) {
        _emit(
          BleProvisionStatus(
            stage: BleProvisionStage.failed,
            rawStatus: 'BLE_RECONNECT_ERROR',
            message: 'Bluetooth reconnect failed: $e',
            isError: true,
          ),
        );
      } else {
        notifyListeners();
        _scheduleAutoReconnect();
      }
      return false;
    } finally {
      _isAutoReconnecting = false;
      notifyListeners();
    }
  }

  Future<void> onAppResumed() async {
    if (_isPinConnected) {
      await requestPinStatus(timeout: const Duration(seconds: 2));
      return;
    }
    if (hasSavedBlePin && !(_shouldSkipAutoReconnect?.call() ?? false)) {
      _reconnectAttempt = 0;
      await autoReconnectSavedPin(silent: true);
    }
  }

  Future<bool> connectToPin(DiscoveredBlePin pin) async {
    if (_isPinConnected &&
        _connectedPin?.id == pin.id &&
        _activeConfigChar != null &&
        _activeStatusChar != null) {
      await _saveLastConnectedPin(pin);
      await _startAndroidKeepAlive(pin.name);
      await requestPinStatus(timeout: const Duration(seconds: 3));
      return true;
    }

    if (_isBusy || _isControlBusy) {
      return false;
    }

    final ready = await ensureBluetoothReady();
    if (!ready) {
      return false;
    }
    await stopScan();
    await disconnectPin(clearStatus: false, userInitiated: false);

    _autoReconnectTimer?.cancel();
    _reconnectAttempt = 0;
    _isControlBusy = true;
    notifyListeners();
    try {
      _emit(
        BleProvisionStatus(
          stage: BleProvisionStage.connecting,
          rawStatus: 'CONNECTING_TO_PIN',
          message: 'Connecting to Pin (${pin.name}) over Bluetooth...',
        ),
      );
      await _establishSession(pin);
      await _saveLastConnectedPin(pin);
      await _startAndroidKeepAlive(pin.name);
      await requestPinStatus(timeout: const Duration(seconds: 3));
      final st = _connectedPinState;
      if (_lastControlError != null) {
        _emit(
          BleProvisionStatus(
            stage: BleProvisionStage.failed,
            rawStatus: 'BLE_LEGACY_FIRMWARE',
            message: _lastControlError!,
            isError: true,
          ),
        );
      } else {
        _emit(
          BleProvisionStatus(
            stage: BleProvisionStage.connected,
            rawStatus: 'BLE_CONNECTED',
            message: (st != null && st.muted)
                ? 'BLE Connected to ${pin.name} • Mic Muted (Offline Mode)'
                : 'BLE Connected to ${pin.name} • Offline Control Active',
            connectedIp:
                (st != null && st.ipAddress.isNotEmpty) ? st.ipAddress : null,
          ),
        );
      }
      return true;
    } catch (e) {
      await disconnectPin(clearStatus: false, userInitiated: false);
      _emit(
        BleProvisionStatus(
          stage: BleProvisionStage.failed,
          rawStatus: 'BLE_CONNECT_ERROR',
          message: 'Bluetooth connect failed: $e',
          isError: true,
        ),
      );
      return false;
    } finally {
      _isControlBusy = false;
      notifyListeners();
    }
  }

  Future<void> disconnectPin({
    bool clearStatus = true,
    bool userInitiated = false,
  }) async {
    _autoReconnectTimer?.cancel();
    _autoReconnectTimer = null;
    if (userInitiated) {
      await _clearSavedPin();
    }
    final prevPin = _connectedPin;
    await _activeStatusSub?.cancel();
    _activeStatusSub = null;
    await _activeConnSub?.cancel();
    _activeConnSub = null;
    _clearSessionRefs();
    await _stopAndroidKeepAlive();
    if (prevPin != null) {
      try {
        await prevPin.device.disconnect();
      } catch (_) {}
    }
    if (clearStatus) {
      _emit(BleProvisionStatus.idle());
    } else {
      notifyListeners();
    }
  }

  Future<bool> requestPinStatus({
    Duration timeout = const Duration(seconds: 5),
  }) async {
    _lastControlError = null;
    if (_testStatusHandler != null) {
      final ok = await _testStatusHandler!();
      if (ok) notifyListeners();
      return ok;
    }
    if (!_isPinConnected || _activeConfigChar == null) return false;

    final completer = Completer<bool>();
    Timer? fallbackReadTimer;
    _pendingStateListener = (BlePinState next) {
      if (!completer.isCompleted) {
        completer.complete(true);
      }
    };
    _pendingControlErrorListener = (BleProvisionStatus err) {
      _lastControlError = err.rawStatus.toUpperCase() == 'DISCONNECTED'
          ? err.message
          : 'Pin firmware does not support BLE mute/status yet (received ${err.rawStatus}). Flash the updated esp32code.txt to the pin.';
      if (!completer.isCompleted) {
        completer.complete(false);
      }
    };

    try {
      await _writeConfigJson(
        _activeConfigChar!,
        jsonEncode(<String, String>{'cmd': 'status'}),
        _activeMtu,
      );
      fallbackReadTimer = Timer(const Duration(milliseconds: 1500), () async {
        if (completer.isCompleted) return;
        final readState = await _readStatusCharacteristic();
        if (!completer.isCompleted) {
          if (readState != null) {
            completer.complete(true);
          } else if (_lastControlError != null) {
            completer.complete(false);
          }
        }
      });
      final ok = await completer.future.timeout(
        timeout,
        onTimeout: () => false,
      );
      if (ok) return true;
      if (_lastControlError != null) return false;

      final finalRead = await _readStatusCharacteristic();
      return finalRead != null;
    } catch (e) {
      _lastControlError ??= 'Bluetooth status query failed: $e';
      debugPrint('[BLE-CTRL] Status query error: $e');
      return false;
    } finally {
      fallbackReadTimer?.cancel();
      _pendingStateListener = null;
      _pendingControlErrorListener = null;
    }
  }

  Future<bool> setPinMuted(
    bool muted, {
    Duration timeout = const Duration(seconds: 7),
  }) async {
    _lastControlError = null;
    if (_testMuteHandler != null) {
      if (_isControlBusy) return false;
      _isControlBusy = true;
      notifyListeners();
      try {
        final ok = await _testMuteHandler!(muted);
        if (ok && _connectedPinState != null) {
          _connectedPinState = _connectedPinState!.copyWith(
            muted: muted,
            recording: muted ? false : _connectedPinState!.recording,
            updatedAt: DateTime.now(),
          );
          _emit(
            BleProvisionStatus(
              stage: BleProvisionStage.connected,
              rawStatus: 'BLE_STATUS',
              message: muted
                  ? 'BLE Connected • Mic Muted (Offline Mode)'
                  : 'BLE Connected • Offline Mode Active',
              connectedIp: _connectedPinState!.ipAddress.isNotEmpty
                  ? _connectedPinState!.ipAddress
                  : null,
            ),
          );
        }
        return ok;
      } finally {
        _isControlBusy = false;
        notifyListeners();
      }
    }

    if (!_isPinConnected || _activeConfigChar == null || _isControlBusy) {
      return false;
    }

    _isControlBusy = true;
    notifyListeners();
    final completer = Completer<bool>();
    Timer? fallbackPollTimer;
    bool readingFallback = false;

    _pendingStateListener = (BlePinState next) {
      if (next.muted == muted && !completer.isCompleted) {
        completer.complete(true);
      }
    };
    _pendingControlErrorListener = (BleProvisionStatus err) {
      _lastControlError = err.rawStatus.toUpperCase() == 'DISCONNECTED'
          ? err.message
          : 'Pin firmware does not support BLE mute yet (received ${err.rawStatus}). Flash the updated esp32code.txt to the pin.';
      if (!completer.isCompleted) {
        completer.complete(false);
      }
    };

    try {
      await _writeConfigJson(
        _activeConfigChar!,
        jsonEncode(<String, String>{'cmd': muted ? 'mute' : 'unmute'}),
        _activeMtu,
      );

      fallbackPollTimer = Timer.periodic(
        const Duration(milliseconds: 1500),
        (_) async {
          if (completer.isCompleted || readingFallback) return;
          readingFallback = true;
          try {
            final readState = await _readStatusCharacteristic();
            if (!completer.isCompleted) {
              if (readState != null && readState.muted == muted) {
                completer.complete(true);
              } else if (_lastControlError != null) {
                completer.complete(false);
              }
            }
          } finally {
            readingFallback = false;
          }
        },
      );

      final ok = await completer.future.timeout(
        timeout,
        onTimeout: () => false,
      );
      if (ok) return true;
      if (_lastControlError != null) return false;

      final finalRead = await _readStatusCharacteristic();
      if (finalRead != null && finalRead.muted == muted) {
        return true;
      }
      _lastControlError ??=
          'No mute confirmation from pin over Bluetooth (MTU=$_activeMtu). Ensure the updated esp32code.txt firmware is flashed and the pin is nearby.';
      return false;
    } catch (e) {
      _lastControlError ??= 'Bluetooth mute write failed: $e';
      debugPrint('[BLE-CTRL] Mute command error: $e');
      return false;
    } finally {
      fallbackPollTimer?.cancel();
      _pendingStateListener = null;
      _pendingControlErrorListener = null;
      _isControlBusy = false;
      notifyListeners();
    }
  }

  Future<BleProvisionStatus> provisionPin({
    required DiscoveredBlePin pin,
    required String ssid,
    required String password,
    required String host,
    Duration timeout = const Duration(seconds: 25),
    bool keepConnected = false,
    String? enrollmentCode,
  }) async {
    if (_isBusy) {
      return _status;
    }
    final ready = await ensureBluetoothReady();
    if (!ready) {
      return _status;
    }
    await stopScan();

    final bool reuseExisting = _isPinConnected &&
        _connectedPin?.id == pin.id &&
        _activeConfigChar != null &&
        _activeStatusChar != null;
    final bool retainAfter = reuseExisting || keepConnected;

    _isBusy = true;
    final completer = Completer<BleProvisionStatus>();
    _pendingWriteDispatched = false;
    _pendingSawWifiConnecting = false;

    try {
      if (!reuseExisting) {
        if (_isPinConnected) {
          await disconnectPin(clearStatus: false);
        }
        _emit(
          BleProvisionStatus(
            stage: BleProvisionStage.connecting,
            rawStatus: 'CONNECTING_TO_PIN',
            message: 'Connecting to Pin (${pin.name})...',
          ),
        );
        await _establishSession(pin);
      }

      _pendingProvisionListener = (BleProvisionStatus parsed) {
        if ((parsed.stage == BleProvisionStage.connected ||
                parsed.stage == BleProvisionStage.failed) &&
            !completer.isCompleted) {
          completer.complete(parsed);
        }
      };

      _emit(
        const BleProvisionStatus(
          stage: BleProvisionStage.sendingWifi,
          rawStatus: 'SENDING_WIFI',
          message: 'Sending Wi-Fi',
        ),
      );

      final payloadJson = jsonEncode(<String, dynamic>{
        'ssid': ssid.trim(),
        'password': password,
        'host': host.trim(),
        if (enrollmentCode != null) 'pairing_code': enrollmentCode,
      });
      await _writeConfigJson(_activeConfigChar!, payloadJson, _activeMtu);
      _pendingWriteDispatched = true;

      _emit(
        const BleProvisionStatus(
          stage: BleProvisionStage.joiningWifi,
          rawStatus: 'PIN_JOINING_WIFI',
          message: 'Pin Joining Wi-Fi',
        ),
      );

      final result = await completer.future.timeout(
        timeout,
        onTimeout: () {
          const timedOut = BleProvisionStatus(
            stage: BleProvisionStage.failed,
            rawStatus: 'TIMEOUT',
            message: wifiTimeoutHint,
            isError: true,
            isWifiTimeout: true,
          );
          _emit(timedOut);
          return timedOut;
        },
      );
      if (retainAfter && _isPinConnected) {
        await _saveLastConnectedPin(pin);
        await _startAndroidKeepAlive(pin.name);
        await requestPinStatus(timeout: const Duration(seconds: 2));
      }
      return result;
    } catch (e) {
      final err = BleProvisionStatus(
        stage: BleProvisionStage.failed,
        rawStatus: 'ERROR',
        message: 'Bluetooth provisioning error: $e',
        isError: true,
      );
      _emit(err);
      return err;
    } finally {
      _pendingProvisionListener = null;
      _pendingWriteDispatched = false;
      _pendingSawWifiConnecting = false;
      if (!retainAfter) {
        await disconnectPin(clearStatus: false);
      }
      _isBusy = false;
      notifyListeners();
    }
  }

  Future<BleProvisionStatus> resetPinWifi({
    required DiscoveredBlePin pin,
    Duration timeout = const Duration(seconds: 10),
    bool keepConnected = false,
    String? enrollmentCode,
  }) async {
    if (_isBusy) {
      return _status;
    }
    final ready = await ensureBluetoothReady();
    if (!ready) {
      return _status;
    }
    await stopScan();

    final bool reuseExisting = _isPinConnected &&
        _connectedPin?.id == pin.id &&
        _activeConfigChar != null &&
        _activeStatusChar != null;
    final bool retainAfter = reuseExisting || keepConnected;

    _isBusy = true;
    final completer = Completer<BleProvisionStatus>();

    try {
      if (!reuseExisting) {
        if (_isPinConnected) {
          await disconnectPin(clearStatus: false);
        }
        _emit(
          BleProvisionStatus(
            stage: BleProvisionStage.resetting,
            rawStatus: 'RESETTING',
            message: 'Connecting to ${pin.name} to reset Wi-Fi...',
          ),
        );
        await _establishSession(pin);
      }

      _pendingProvisionListener = (BleProvisionStatus parsed) {
        if (parsed.rawStatus.toUpperCase() == 'READY' &&
            !completer.isCompleted) {
          completer.complete(
            const BleProvisionStatus(
              stage: BleProvisionStage.idle,
              rawStatus: 'READY',
              message:
                  'Pin Wi-Fi credentials cleared. Ready for new Wi-Fi setup.',
            ),
          );
        }
      };

      await _writeConfigJson(
        _activeConfigChar!,
        jsonEncode(<String, String>{'cmd': 'reset_wifi'}),
        _activeMtu,
      );

      final result = await completer.future.timeout(
        timeout,
        onTimeout: () => const BleProvisionStatus(
          stage: BleProvisionStage.idle,
          rawStatus: 'RESET_SENT',
          message: 'Reset command sent to pin over Bluetooth.',
        ),
      );
      _emit(result);
      if (retainAfter && _isPinConnected) {
        await _saveLastConnectedPin(pin);
        await _startAndroidKeepAlive(pin.name);
        await requestPinStatus(timeout: const Duration(seconds: 2));
      }
      return result;
    } catch (e) {
      final err = BleProvisionStatus(
        stage: BleProvisionStage.failed,
        rawStatus: 'RESET_ERROR',
        message: 'Bluetooth reset error: $e',
        isError: true,
      );
      _emit(err);
      return err;
    } finally {
      _pendingProvisionListener = null;
      if (!retainAfter) {
        await disconnectPin(clearStatus: false);
      }
      _isBusy = false;
      notifyListeners();
    }
  }
}
