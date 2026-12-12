// The app opens on the chat, with the mode picker and an empty chat prompt.

import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis_app/main.dart';

void main() {
  testWidgets('JARVIS opens on an empty chat with the mode picker', (tester) async {
    await tester.pumpWidget(const JarvisApp());
    await tester.pump();
    expect(find.text('JARVIS'), findsOneWidget);
    expect(find.text('How can I help?'), findsOneWidget);
    expect(find.textContaining('Mid'), findsOneWidget);
  });
}
