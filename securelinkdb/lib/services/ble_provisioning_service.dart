import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_blue_plus/flutter_blue_plus.dart';
import 'package:permission_handler/permission_handler.dart';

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

  void _emit(BleProvisionStatus next) {
    _status = next;
    _statusController.add(next);
    notifyListeners();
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
      final statuses = await <Permission>[
        Permission.bluetoothScan,
        Permission.bluetoothConnect,
        Permission.locationWhenInUse,
      ].request();

      final scanStatus = statuses[Permission.bluetoothScan];
      final connectStatus = statuses[Permission.bluetoothConnect];
      final scanGranted = scanStatus?.isGranted ?? false;
      final connectGranted = connectStatus?.isGranted ?? false;
      final permanentlyDenied =
          (scanStatus?.isPermanentlyDenied ?? false) ||
          (connectStatus?.isPermanentlyDenied ?? false);
      if (!scanGranted || !connectGranted) {
        _emit(
          BleProvisionStatus(
            stage: BleProvisionStage.failed,
            rawStatus: permanentlyDenied
                ? 'PERMISSION_DENIED'
                : 'PERMISSION_REQUIRED',
            message: permanentlyDenied
                ? 'Bluetooth permission permanently denied. Enable Nearby Devices in Android Settings.'
                : 'Bluetooth (Nearby Devices) permission is required to scan for pins.',
            isError: true,
          ),
        );
        return false;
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

      await FlutterBluePlus.startScan(
        timeout: timeout,
        androidScanMode: AndroidScanMode.lowLatency,
        androidUsesFineLocation: false,
      );
      await Future.delayed(timeout);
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
    try {
      await FlutterBluePlus.stopScan();
    } catch (_) {}
    _isScanning = false;
    notifyListeners();
  }

  Future<({BluetoothCharacteristic config, BluetoothCharacteristic status})>
  _connectAndDiscover(BluetoothDevice device) async {
    await device.connect(
      license: License.nonprofit,
      timeout: const Duration(seconds: 12),
      autoConnect: false,
    );

    if (Platform.isAndroid) {
      try {
        await device.requestMtu(512);
      } catch (e) {
        debugPrint('[BLE-PROV] MTU 512 request notice: $e');
      }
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

    return (config: configChar, status: statusChar);
  }

  Future<BleProvisionStatus> provisionPin({
    required DiscoveredBlePin pin,
    required String ssid,
    required String password,
    required String host,
    Duration timeout = const Duration(seconds: 25),
  }) async {
    if (_isBusy) {
      return _status;
    }
    final ready = await ensureBluetoothReady();
    if (!ready) {
      return _status;
    }
    await stopScan();

    _isBusy = true;
    StreamSubscription<List<int>>? statusSub;
    final completer = Completer<BleProvisionStatus>();

    try {
      _emit(
        BleProvisionStatus(
          stage: BleProvisionStage.connecting,
          rawStatus: 'CONNECTING_TO_PIN',
          message: 'Connecting to Pin (${pin.name})...',
        ),
      );

      final chars = await _connectAndDiscover(pin.device);

      await chars.status.setNotifyValue(true);
      statusSub = chars.status.onValueReceived.listen((bytes) {
        if (bytes.isEmpty) return;
        final text = utf8.decode(bytes, allowMalformed: true).trim();
        if (text.isEmpty) return;
        final parsed = parseStatusPayload(text);
        _emit(parsed);
        if ((parsed.stage == BleProvisionStage.connected ||
                parsed.stage == BleProvisionStage.failed) &&
            !completer.isCompleted) {
          completer.complete(parsed);
        }
      });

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
      });
      await chars.config.write(
        utf8.encode(payloadJson),
        withoutResponse: chars.config.properties.write == false,
      );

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
      await statusSub?.cancel();
      try {
        await pin.device.disconnect();
      } catch (_) {}
      _isBusy = false;
      notifyListeners();
    }
  }

  Future<BleProvisionStatus> resetPinWifi({
    required DiscoveredBlePin pin,
    Duration timeout = const Duration(seconds: 10),
  }) async {
    if (_isBusy) {
      return _status;
    }
    final ready = await ensureBluetoothReady();
    if (!ready) {
      return _status;
    }
    await stopScan();

    _isBusy = true;
    StreamSubscription<List<int>>? statusSub;
    final completer = Completer<BleProvisionStatus>();

    try {
      _emit(
        BleProvisionStatus(
          stage: BleProvisionStage.resetting,
          rawStatus: 'RESETTING',
          message: 'Connecting to ${pin.name} to reset Wi-Fi...',
        ),
      );

      final chars = await _connectAndDiscover(pin.device);
      await chars.status.setNotifyValue(true);
      statusSub = chars.status.onValueReceived.listen((bytes) {
        if (bytes.isEmpty) return;
        final text = utf8.decode(bytes, allowMalformed: true).trim();
        if (text.isEmpty) return;
        final parsed = parseStatusPayload(text);
        if (parsed.rawStatus.toUpperCase() == 'READY' && !completer.isCompleted) {
          completer.complete(
            const BleProvisionStatus(
              stage: BleProvisionStage.idle,
              rawStatus: 'READY',
              message:
                  'Pin Wi-Fi credentials cleared. Ready for new Wi-Fi setup.',
            ),
          );
        }
      });

      await chars.config.write(
        utf8.encode(jsonEncode(<String, String>{'cmd': 'reset_wifi'})),
        withoutResponse: chars.config.properties.write == false,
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
      await statusSub?.cancel();
      try {
        await pin.device.disconnect();
      } catch (_) {}
      _isBusy = false;
      notifyListeners();
    }
  }
}
