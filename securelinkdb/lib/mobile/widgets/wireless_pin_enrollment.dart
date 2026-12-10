import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:qr_flutter/qr_flutter.dart';

import '../../backend_launcher.dart';
import '../../services/ble_provisioning_service.dart';

class WirelessPinInvite {
  final String code;
  final Uri hub;
  final int expiresAt;
  const WirelessPinInvite(this.code, this.hub, this.expiresAt);

  static WirelessPinInvite parse(String raw) {
    final data = jsonDecode(raw);
    if (data is! Map || data['type'] != 'securelink_pin_enrollment') {
      throw const FormatException('Scan the Add Pin QR, not a companion invitation.');
    }
    final code = data['code'];
    final hub = Uri.tryParse(data['hub']?.toString() ?? '');
    final address = hub == null ? null : InternetAddress.tryParse(hub.host);
    final octets = address?.rawAddress;
    final isLan = address?.type == InternetAddressType.IPv4 && octets != null &&
        (octets[0] == 10 ||
            (octets[0] == 172 && octets[1] >= 16 && octets[1] <= 31) ||
            (octets[0] == 192 && octets[1] == 168));
    if (code is! String || !RegExp(r'^[0-9a-f]{32}$').hasMatch(code) ||
        hub == null || !isLan || hub.scheme != 'http' || hub.userInfo.isNotEmpty ||
        hub.hasQuery || hub.hasFragment || (hub.path.isNotEmpty && hub.path != '/') ||
        !hub.hasPort || hub.port < 1 || hub.port > 65535 || data['expires_at'] is! int) {
      throw const FormatException('This setup QR is not valid for a local SecureLink dashboard.');
    }
    return WirelessPinInvite(code, hub, data['expires_at'] as int);
  }
}

Future<Map<String, dynamic>> _enrollmentPost(
  Uri hub, String action, Map<String, String> payload, {bool desktop = false}
) async {
  final client = HttpClient()..connectionTimeout = const Duration(seconds: 3);
  try {
    final request = await client.postUrl(hub.replace(path: '/api/pin/wireless-invite$action'));
    request.followRedirects = false;
    request.headers.contentType = ContentType.json;
    if (desktop) ServerManager.authorizeLocalEnrollment(request);
    request.write(jsonEncode(payload));
    final response = await request.close().timeout(const Duration(seconds: 4));
    final raw = await response.transform(utf8.decoder).join().timeout(const Duration(seconds: 4));
    final data = jsonDecode(raw) as Map<String, dynamic>;
    if (response.statusCode != 200) {
      throw StateError(data['detail']?.toString() ?? 'The SecureLink dashboard rejected this request.');
    }
    return data;
  } finally {
    client.close(force: true);
  }
}

class WirelessPinInvitePanel extends StatefulWidget {
  const WirelessPinInvitePanel({super.key});

  @override
  State<WirelessPinInvitePanel> createState() => _WirelessPinInvitePanelState();
}

class _WirelessPinInvitePanelState extends State<WirelessPinInvitePanel> {
  static final _local = Uri.parse('http://127.0.0.1:8080');
  WirelessPinInvite? _invite;
  String? _qr;
  String _status = 'Use a staff phone on the same network to add a pin without USB.';
  Timer? _timer;
  bool _busy = false;
  bool _polling = false;

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _create() async {
    _timer?.cancel();
    setState(() {
      _busy = true;
      _invite = null;
      _qr = null;
      _status = 'Creating setup QR…';
    });
    try {
      final data = await _enrollmentPost(_local, '', {}, desktop: true);
      final qr = jsonEncode(data);
      final invite = WirelessPinInvite.parse(qr);
      if (!mounted) return;
      setState(() {
        _qr = qr;
        _invite = invite;
        _status = 'Scan in SecureLink → Setup → Scan Add Pin QR. Expires in 5 minutes.';
      });
      _timer = Timer.periodic(const Duration(seconds: 2), (_) => _poll(invite));
    } catch (_) {
      if (mounted) setState(() => _status = 'Could not create a QR. Let this desktop app start the server, and check its local network.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _poll(WirelessPinInvite invite) async {
    if (_polling || !mounted || _invite != invite) return;
    _polling = true;
    try {
      final data = await _enrollmentPost(_local, '/status', {'code': invite.code});
      if (!mounted || _invite != invite) return;
      final device = data['device_id'];
      switch (data['state']) {
        case 'ready':
          _timer?.cancel();
          setState(() {
            _qr = null;
            _status = 'Ready: $device authenticated with this dashboard over Wi-Fi.';
          });
          break;
        case 'expired':
          _timer?.cancel();
          setState(() {
            _qr = null;
            _status = 'Setup QR expired. Create a new one to retry.';
          });
          break;
        case 'connecting':
          setState(() => _status = 'Waiting for $device to authenticate over Wi-Fi…');
          break;
      }
    } catch (_) {
      if (mounted && _invite == invite) {
        final expired = DateTime.now().millisecondsSinceEpoch ~/ 1000 >= invite.expiresAt;
        if (expired) _timer?.cancel();
        setState(() {
          if (expired) _qr = null;
          _status = expired ? 'Setup QR expired. Create a new one.' : 'Waiting for the dashboard to report pin status…';
        });
      }
    } finally {
      _polling = false;
    }
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Text(_status, textAlign: TextAlign.center),
        if (_qr case final String qr) ...[
          const SizedBox(height: 12),
          Container(
            color: Colors.white,
            padding: const EdgeInsets.all(8),
            child: QrImageView(data: qr, size: 176, backgroundColor: Colors.white),
          ),
        ],
        const SizedBox(height: 8),
        FilledButton.icon(
          onPressed: _busy ? null : _create,
          icon: const Icon(Icons.qr_code_rounded),
          label: Text(_qr == null ? 'Create Add Pin QR' : 'Replace setup QR'),
        ),
      ],
    );
  }
}

class WirelessPinPhoneSetup extends StatefulWidget {
  const WirelessPinPhoneSetup({super.key});

  @override
  State<WirelessPinPhoneSetup> createState() => _WirelessPinPhoneSetupState();
}

class _WirelessPinPhoneSetupState extends State<WirelessPinPhoneSetup> {
  final _ble = BleProvisioningService();
  final _scanner = MobileScannerController(formats: [BarcodeFormat.qrCode]);
  final _ssid = TextEditingController();
  final _password = TextEditingController();
  WirelessPinInvite? _invite;
  List<DiscoveredBlePin> _pins = [];
  DiscoveredBlePin? _pin;
  bool _busy = false;
  bool _ready = false;
  String _message = 'Scan the temporary Add Pin QR on the school dashboard.';

  @override
  void dispose() {
    _scanner.dispose();
    _ssid.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _detected(BarcodeCapture capture) async {
    if (_busy || _invite != null) return;
    final payload = capture.barcodes.firstOrNull?.rawValue;
    if (payload == null) return;
    setState(() => _busy = true);
    try {
      final invite = WirelessPinInvite.parse(payload);
      final state = await _enrollmentPost(invite.hub, '/status', {'code': invite.code});
      if (state['state'] == 'expired' || state['state'] == 'ready') {
        throw StateError('Ask the dashboard for a new setup QR.');
      }
      if (!mounted) return;
      await _scanner.stop();
      if (!mounted) return;
      setState(() {
        _invite = invite;
        _message = 'Find nearby pins and select the one you’re setting up.';
      });
    } on FormatException catch (error) {
      if (mounted) setState(() => _message = error.message);
    } catch (_) {
      if (mounted) setState(() => _message = 'Check that your phone is on the school network and scan a current Add Pin QR.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _scan() async {
    setState(() {
      _busy = true;
      _pin = null;
      _message = 'Looking for nearby pins…';
    });
    try {
      final pins = await _ble.scanForNearbyPins();
      if (mounted) setState(() {
        _pins = pins;
        _message = pins.isEmpty ? 'No pins found. Keep the pin nearby in setup mode, then retry.' : 'Select the pin you physically have.';
      });
    } catch (_) {
      if (mounted) setState(() => _message = 'Bluetooth scan failed. Check Bluetooth and grant its permission.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _provision() async {
    final invite = _invite;
    final pin = _pin;
    final network = _ssid.text.trim();
    if (pin == null || invite == null || network.isEmpty) return;
    setState(() {
      _busy = true;
      _message = 'Connecting to the selected pin over Bluetooth…';
    });
    try {
      final connected = await _ble.connectToPin(pin);
      if (!mounted) return;
      final id = _ble.connectedPinState?.deviceId.trim().toUpperCase();
      if (!connected || id == null || !RegExp(r'^PIN-[A-Z0-9]{1,24}$').hasMatch(id)) {
        throw StateError('Could not confirm the pin identity. Power on the pin and try again.');
      }
      await _enrollmentPost(invite.hub, '/select', {'code': invite.code, 'device_id': id});
      if (!mounted) return;
      setState(() => _message = 'Sending Wi-Fi settings. Waiting for $id to authenticate…');
      final result = await _ble.provisionPin(
        pin: pin, ssid: network, password: _password.text, host: invite.hub.toString(),
        enrollmentCode: invite.code,
      );
      if (!mounted) return;
      _password.clear();
      if (result.stage == BleProvisionStage.connected) {
        setState(() => _message = 'Wi-Fi joined. Waiting for school dashboard authentication…');
      }
      for (var attempt = 0; mounted && attempt < 20; attempt++) {
        final state = await _enrollmentPost(invite.hub, '/status', {'code': invite.code});
        if (!mounted) return;
        if (state['state'] == 'ready' && state['device_id'] == id) {
          setState(() {
            _ready = true;
            _message = 'Ready. $id authenticated with the school dashboard.';
          });
          return;
        }
        if (state['state'] == 'expired') {
          throw StateError('Setup QR expired. Create a new QR and try again.');
        }
        await Future<void>.delayed(const Duration(seconds: 2));
      }
      if (mounted) setState(() => _message = result.stage == BleProvisionStage.connected
          ? 'Wi-Fi joined, but the dashboard did not authenticate the pin. Check the school network and matching firmware.'
          : 'The pin did not finish setup. Check the Wi-Fi password, then retry.');
    } on StateError catch (error) {
      if (mounted) setState(() => _message = error.message.toString());
    } catch (_) {
      if (mounted) setState(() => _message = 'Could not confirm enrollment. Check the dashboard and try again.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Add a school pin')),
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: ListView(
            children: [
              Text(_message, style: Theme.of(context).textTheme.titleMedium),
              const SizedBox(height: 12),
              if (_busy) const LinearProgressIndicator(),
              if (_invite == null)
                SizedBox(height: 300, child: MobileScanner(controller: _scanner, onDetect: _detected))
              else if (!_ready) ...[
                OutlinedButton.icon(onPressed: _busy ? null : _scan, icon: const Icon(Icons.bluetooth_searching), label: const Text('Find nearby pins')),
                for (final pin in _pins)
                  ListTile(
                    enabled: !_busy,
                    selected: _pin == pin,
                    leading: Icon(_pin == pin ? Icons.check_circle : Icons.bluetooth),
                    title: Text(pin.name),
                    onTap: _busy ? null : () => setState(() => _pin = pin),
                  ),
                TextField(controller: _ssid, enabled: !_busy, decoration: const InputDecoration(labelText: 'School Wi-Fi name (2.4 GHz)'), onChanged: (_) => setState(() {})),
                TextField(controller: _password, enabled: !_busy, obscureText: true, decoration: const InputDecoration(labelText: 'School Wi-Fi password')),
                const SizedBox(height: 12),
                FilledButton(onPressed: _busy || _pin == null || _ssid.text.trim().isEmpty ? null : _provision, child: const Text('Connect pin')),
              ] else
                FilledButton(onPressed: () => Navigator.pop(context), child: const Text('Done')),
            ],
          ),
        ),
      ),
    );
  }
}
