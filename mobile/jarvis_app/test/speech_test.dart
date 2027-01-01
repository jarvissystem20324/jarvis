// 17.0: the phone's speech service, with the real plugin and a pretend Android behind it.

import 'dart:async';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis_app/core/speech.dart';

const channel = MethodChannel('plugin.csdcorp.com/speech_to_text');

Future<void> android(String method, Object value) => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
    .handlePlatformMessage(channel.name, channel.codec.encodeMethodCall(MethodCall(method, value)), (_) {});
Future<void> wait(int ms) => Future.delayed(Duration(milliseconds: ms));
Future<void> says(String words, {bool last = false}) =>
    android('textRecognition', '{"alternates":[{"recognizedWords":"$words","confidence":0.9}],"resultType":${last ? 2 : 0}}');

/// What Android sends when something goes wrong, or nobody speaks.
Future<void> fails(String code) async {
  await wait(50);
  await android('notifyStatus', 'listening');
  await android('notifyStatus', 'notListening');
  await android('notifyStatus', 'doneNoResult');
  await android('notifyError', '{"errorMsg":"$code","permanent":true}');
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
      .setMockMethodCallHandler(channel, (_) async => true));

  test('every time the screen is opened, silence and errors end the listening with a sentence', () async {
    for (final code in ['error_speech_timeout', 'error_network', 'error_no_match']) {
      final speech = PhoneSpeech(); // a new screen makes a new one; the plugin underneath stays the same
      final heard = speech.listen(turkish: true, heard: (_) {});
      unawaited(fails(code));
      await expectLater(heard.timeout(const Duration(seconds: 4)),
          throwsA(isA<SpeechProblem>().having((e) => e.message, 'message', speechWords(code))));
    }
  });

  test('stopping, and listening again at once: the new words are not lost', () async {
    final speech = PhoneSpeech();
    final first = speech.listen(turkish: false, heard: (_) {});
    await wait(50);
    await speech.stop();
    await says('make slides', last: true);
    expect(await first, 'make slides');
    final written = <String>[];
    final second = speech.listen(turkish: false, heard: written.add);
    await wait(2300); // the first one's two seconds are over by now
    await says('about volcanoes', last: true);
    expect(await second.timeout(const Duration(seconds: 3)), 'about volcanoes');
    expect(written, ['about volcanoes']);
  });

  test('stopped, and the service says nothing more: what was heard so far counts', () async {
    final speech = PhoneSpeech();
    final heard = speech.listen(turkish: true, heard: (_) {});
    await wait(50);
    await says('slayt');
    await speech.stop();
    expect(await heard.timeout(const Duration(seconds: 4)), 'slayt');
  });
}
