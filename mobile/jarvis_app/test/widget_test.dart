// The app opens on the chat, with the mode picker and an empty chat prompt.

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis_app/main.dart';
import 'package:jarvis_app/ui/images_screen.dart';

void main() {
  testWidgets('JARVIS opens on an empty chat with the mode picker', (tester) async {
    await tester.pumpWidget(const JarvisApp());
    await tester.pump();
    expect(find.text('JARVIS'), findsOneWidget);
    expect(find.text('How can I help?'), findsOneWidget);
    expect(find.textContaining('Mid'), findsOneWidget);
  });

  testWidgets('15.0.2: Image Gen is one tap from the chat', (tester) async {
    await tester.pumpWidget(const JarvisApp());
    await tester.pump();
    expect(find.byTooltip('Image Gen'), findsOneWidget);
    await tester.tap(find.byTooltip('Image Gen'));
    await tester.pumpAndSettle();
    expect(find.text('Generate Image'), findsOneWidget);
  });

  testWidgets('15.0.2: Image Gen shows the description, the shapes and Generate', (tester) async {
    await tester.pumpWidget(MaterialApp(home: ImagesScreen(prompt: 'a cat astronaut')));
    await tester.pump();
    expect(find.text('a cat astronaut'), findsOneWidget);
    for (final shape in ['Square', 'Portrait', 'Landscape']) {
      expect(find.text(shape), findsOneWidget);
    }
    expect(find.byKey(const Key('generate-image')), findsOneWidget);
  });
}
