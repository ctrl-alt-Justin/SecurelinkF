import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:securelinkdb/stage2_status.dart';

void main() {
  group('Stage2Info.fromJson', () {
    test('parses nested stage2 VERIFIED payload', () {
      final info = Stage2Info.fromJson({
        'id': 'EVT-1',
        'stage2': {
          'stage2_status': 'VERIFIED',
          'stage2_model': 'gemini-3.1-flash-lite',
          'voice_tone': 'joking',
          'context_reason': 'Playful teasing about a game with audible laughter.',
          'stage2_error': null,
        },
      });

      expect(info.status, 'VERIFIED');
      expect(info.isVerified, isTrue);
      expect(info.model, 'gemini-3.1-flash-lite');
      expect(info.voiceTone, 'joking');
      expect(
        info.contextReason,
        'Playful teasing about a game with audible laughter.',
      );
      expect(info.error, isNull);
    });

    test('parses flat FAILED_FALLBACK payload with short error string', () {
      final info = Stage2Info.fromJson({
        'stage2_status': 'FAILED_FALLBACK',
        'stage2_model': 'gemini-2.5-flash-lite',
        'stage2_error': '503 Service Unavailable',
      });

      expect(info.status, 'FAILED_FALLBACK');
      expect(info.isFailedFallback, isTrue);
      expect(info.model, 'gemini-2.5-flash-lite');
      expect(info.error, '503 Service Unavailable');
    });

    test('defaults to SKIPPED for local calm speech', () {
      final info = Stage2Info.fromJson({'transcript': 'Kumain ka na?'});

      expect(info.status, 'SKIPPED');
      expect(info.isSkipped, isTrue);
      expect(info.model, isNull);
      expect(info.contextReason, isNull);
    });
  });

  group('Stage 2 dashboard widgets', () {
    testWidgets('renders Local Only (Safe) chip when SKIPPED', (tester) async {
      const stage2 = Stage2Info(status: 'SKIPPED');
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(body: Stage2StatusChip(stage2: stage2)),
        ),
      );

      expect(find.text('Local Only (Safe)'), findsOneWidget);
    });

    testWidgets(
      'renders AI Verified chip with tone, model, and context reason when VERIFIED',
      (tester) async {
        const stage2 = Stage2Info(
          status: 'VERIFIED',
          model: 'gemini-3.5-flash-lite',
          voiceTone: 'aggressive',
          contextReason:
              'Speaker shouted an angry physical threat toward a classmate.',
        );
        await tester.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: Column(
                children: [
                  const Stage2StatusChip(stage2: stage2),
                  Stage2ContextReasonBox(reason: stage2.contextReason),
                ],
              ),
            ),
          ),
        );

        expect(
          find.text('AI Verified • Tone: aggressive • gemini-3.5-flash-lite'),
          findsOneWidget,
        );
        expect(
          find.text(
            'Speaker shouted an angry physical threat toward a classmate.',
          ),
          findsOneWidget,
        );
      },
    );

    testWidgets(
      'renders AI Failed warning chip with error when FAILED_FALLBACK',
      (tester) async {
        const stage2 = Stage2Info(
          status: 'FAILED_FALLBACK',
          model: 'gemini-2.5-flash-lite',
          error: '503 Service Unavailable',
        );
        await tester.pumpWidget(
          const MaterialApp(
            home: Scaffold(body: Stage2StatusChip(stage2: stage2)),
          ),
        );

        expect(
          find.text('AI Failed (Stage 1 Fallback): 503 Service Unavailable'),
          findsOneWidget,
        );
      },
    );

    testWidgets('GeminiHealthPill renders healthy and failing states', (
      tester,
    ) async {
      final healthy = GeminiHealthStatus.fromJson({
        'configured': true,
        'healthy': true,
        'last_model': 'gemini-3.1-flash-lite',
        'last_status': 'VERIFIED',
        'last_error': null,
        'today_call_count': 4,
      });
      await tester.pumpWidget(
        MaterialApp(home: Scaffold(body: GeminiHealthPill(health: healthy))),
      );
      expect(find.text('AI Healthy • 4 today'), findsOneWidget);

      final failing = GeminiHealthStatus.fromJson({
        'configured': true,
        'healthy': false,
        'last_model': 'gemini-2.5-flash-lite',
        'last_status': 'FAILED_FALLBACK',
        'last_error': '429 Quota Exceeded',
        'today_call_count': 5,
      });
      await tester.pumpWidget(
        MaterialApp(home: Scaffold(body: GeminiHealthPill(health: failing))),
      );
      expect(find.text('AI Failing (5)'), findsOneWidget);
    });
  });
}
