import 'package:flutter_test/flutter_test.dart';
import 'package:securelinkdb/mobile/services/mobile_server_service.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    MobileServerService().setCloudTunnelUrl(null, enable: false);
  });

  tearDown(() {
    MobileServerService().setCloudTunnelUrl(null, enable: false);
  });

  test('IncidentReport.fromJson prefers audio_url and rewrites /recordings and /api/review/audio URLs to baseHttpUrl', () {
    final service = MobileServerService();
    final base = service.baseHttpUrl;

    final relativeReview = IncidentReport.fromJson({
      'id': 'EVT-1',
      'device_id': 'PIN-01',
      'audio_url': '/api/review/audio/EVT-1?token=tok123',
      'audio_file': 'EVT-1.wav',
    });
    expect(relativeReview.audioUrl, '$base/api/review/audio/EVT-1?token=tok123');
    expect(relativeReview.audioFile, 'EVT-1.wav');

    final loopbackReview = IncidentReport.fromJson({
      'id': 'EVT-2',
      'device_id': 'PIN-01',
      'audio_url': 'http://127.0.0.1:8080/api/review/audio/EVT-2?token=tok456',
      'audio_file': 'EVT-2.wav',
    });
    expect(loopbackReview.audioUrl, '$base/api/review/audio/EVT-2?token=tok456');

    final lanAndOldTunnel = IncidentReport.fromJson({
      'id': 'EVT-3',
      'device_id': 'PIN-01',
      'audio_url': 'http://192.168.1.42:8080/api/review/audio/EVT-3?token=tok789',
      'snapshot_url': 'https://old-dead.trycloudflare.com/recordings/snapshots/snap_PIN-01_1.jpg',
      'audio_file': 'EVT-3.wav',
      'snapshot_file': 'snap_PIN-01_1.jpg',
    });
    expect(lanAndOldTunnel.audioUrl, '$base/api/review/audio/EVT-3?token=tok789');
    expect(lanAndOldTunnel.snapshotUrl, '$base/recordings/snapshots/snap_PIN-01_1.jpg');

    service.setCloudTunnelUrl('https://active-tunnel.trycloudflare.com', enable: true);
    expect(
      service.resolveMediaUrl('http://192.168.1.42:8080/recordings/audio/EVT-3.wav'),
      'https://active-tunnel.trycloudflare.com/recordings/audio/EVT-3.wav',
    );
    expect(
      service.resolveMediaUrl('https://stale-tunnel.trycloudflare.com/recordings/snapshots/snap.jpg'),
      'https://active-tunnel.trycloudflare.com/recordings/snapshots/snap.jpg',
    );
  });

  test('IncidentReport.fromJson falls back to audio_review_url then audio_file', () {
    final service = MobileServerService();
    final base = service.baseHttpUrl;

    final viaReviewFallback = IncidentReport.fromJson({
      'id': 'EVT-4',
      'device_id': 'PIN-01',
      'audio_url': '',
      'audio_review_url': '/api/review/audio/EVT-4?token=tokrev',
      'audio_file': 'EVT-4.wav',
    });
    expect(viaReviewFallback.audioUrl, '$base/api/review/audio/EVT-4?token=tokrev');

    final viaAudioFile = IncidentReport.fromJson({
      'id': 'EVT-5',
      'device_id': 'PIN-01',
      'audio_file': 'EVT-5.wav',
    });
    expect(viaAudioFile.audioUrl, '$base/recordings/audio/EVT-5.wav');
  });
}
