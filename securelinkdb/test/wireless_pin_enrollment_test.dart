import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:securelinkdb/mobile/widgets/wireless_pin_enrollment.dart';

void main() {
  String qr({String kind = 'securelink_pin_enrollment',
    String hub = 'http://192.168.1.20:8080',
    String code = '0123456789abcdef0123456789abcdef'}) => jsonEncode({
      'type': kind, 'code': code, 'hub': hub, 'expires_at': 2000000000,
    });

  test('parses a dedicated staff Add Pin QR using the school LAN', () {
    final parsed = WirelessPinInvite.parse(qr());
    expect(parsed.hub.host, '192.168.1.20');
    expect(parsed.code.length, 32);
  });
  test('rejects companion invitations, short codes and non-LAN endpoints', () {
    for (final raw in [
      qr(kind: 'mobile_pairing'), qr(code: '123456'),
      qr(hub: 'http://127.0.0.1:8080'), qr(hub: 'http://example.com:8080'),
      qr(hub: 'http://192.168.1.20:8080/wrong'), qr(hub: 'http://me@192.168.1.20:8080'),
    ]) {
      expect(() => WirelessPinInvite.parse(raw), throwsFormatException);
    }
  });
}
