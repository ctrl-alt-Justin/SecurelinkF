import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:securelinkdb/incident_review.dart';

void main() {
  testWidgets('Reviewer can mark a transcript word and correct it', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Builder(
            builder: (context) {
              return TextButton(
                onPressed: () => showTrainingFeedback(
                  context,
                  incidentId: 'sample',
                  transcript: 'Pakiabot ang piñata.',
                ),
                child: const Text('Review'),
              );
            },
          ),
        ),
      ),
    );
    await tester.tap(find.text('Review'));
    await tester.pumpAndSettle();
    final selected = find.widgetWithText(ChoiceChip, 'piñata');
    await tester.tap(selected);
    await tester.pumpAndSettle();
    expect(tester.widget<ChoiceChip>(selected).selected, isTrue);
    expect(
      tester.widget<TextField>(find.byType(TextField)).controller!.text,
      'piñata',
    );
    await tester.enterText(find.byType(TextField), 'kagamitan');
    final save = find.widgetWithText(FilledButton, 'Add to dataset');
    expect(tester.widget<FilledButton>(save).onPressed, isNull);
    await tester.tap(find.byType(CheckboxListTile).last);
    await tester.pumpAndSettle();
    expect(tester.widget<FilledButton>(save).onPressed, isNotNull);
    expect(tester.takeException(), isNull);
  });
}
