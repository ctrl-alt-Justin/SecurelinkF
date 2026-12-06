import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:benchmark_app/main.dart';

void main() {
  testWidgets('BenchmarkApp renders header, script, buttons, and log panel', (
    WidgetTester tester,
  ) async {
    final sampleState = <String, dynamic>{
      'distance': '0.3m',
      'noise_condition': 'fan_on',
      'trial_index': 0,
      'total_trials': 20,
      'completed_count': 0,
      'status': 'READY_FOR_REVIEW',
      'interruption_reason': null,
      'usb_connected': true,
      'usb_device_id': 'PIN-F360',
      'usb_port': 'COM5',
      'current_trial': <String, dynamic>{
        'trial_id': 'T-01',
        'language': 'tl',
        'reference_text': 'Magandang umaga po, anong oras po ang klase natin ngayon?',
        'expected_level': 'NORMAL',
      },
      'last_result': <String, dynamic>{
        'duration_s': 2.1,
        'asr_status': 'TRANSCRIBED',
        'asr_transcript': 'Magandang umaga po anong oras po ang klase natin ngayon',
        'wer': 0.0,
        'predicted_level': 'NORMAL',
        'predicted_score': 0.0,
        'total_ms': 185.4,
      },
      'counters': <String, dynamic>{
        'usb_complete_count': 0,
        'interrupted_usb_streams': 0,
        'retries_current_trial': 0,
        'missed_vad_attempts_total': 0,
      },
      'recent_logs': <String>['[06:45:00] T-01 READY: TRANSCRIBED'],
    };

    await tester.pumpWidget(
      BenchmarkApp(
        enablePolling: false,
        initialState: sampleState,
        postFn: (path, [body]) async => sampleState,
      ),
    );

    expect(find.text('SecureLink Live-Audio Benchmark'), findsOneWidget);
    expect(find.text('READY'), findsOneWidget);
    expect(
      find.text('"Magandang umaga po, anong oras po ang klase natin ngayon?"'),
      findsOneWidget,
    );
    expect(find.text('Arm / Record'), findsOneWidget);
    expect(find.text('Restart Recording'), findsOneWidget);
    expect(find.text('Accept & Next'), findsOneWidget);
    expect(find.text('Save & Quit'), findsOneWidget);

    await tester.scrollUntilVisible(
      find.text('[06:45:00] T-01 READY: TRANSCRIBED'),
      100,
      scrollable: find.byType(Scrollable).last,
    );
    expect(find.text('[06:45:00] T-01 READY: TRANSCRIBED'), findsOneWidget);
  });
}
