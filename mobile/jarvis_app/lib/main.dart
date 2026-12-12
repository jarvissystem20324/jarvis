// JARVIS for Android (15.0).
//
// Works fully without an account: add your own AI key in Settings and chat.
// An optional JARVIS account brings your chats and keys from your PC and keeps
// them in sync, end-to-end encrypted (see lib/core/crypto.dart).

import 'package:flutter/material.dart';

import 'ui/chat_screen.dart';
import 'ui/theme.dart';

void main() => runApp(const JarvisApp());

class JarvisApp extends StatelessWidget {
  const JarvisApp({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'JARVIS',
        debugShowCheckedModeBanner: false,
        theme: jarvisTheme(),
        home: const ChatScreen(),
      );
}
