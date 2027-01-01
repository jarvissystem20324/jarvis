// 17.0: say a job instead of typing it. The phone's own speech service writes it down (often Google's), so no API key
// is needed. JARVIS gets only the words, and nothing is sent to the PC before you press Send.

import 'dart:async';

import 'package:speech_to_text/speech_to_text.dart';

class SpeechProblem implements Exception {
  SpeechProblem(this.message);
  final String message;
  @override
  String toString() => message;
}

abstract class Speech {
  /// Listens until the person stops talking or [stop] is called. [heard] gets the words so far; the last of them are
  /// returned. Throws [SpeechProblem].
  Future<String> listen({required bool turkish, required void Function(String) heard});
  Future<void> stop();
}

/// The phone's error codes, in words.
String speechWords(String code) => switch (code) {
      'error_permission' => "JARVIS isn't allowed to use the microphone. Allow it in your phone's settings, then try again.",
      'error_no_match' || 'error_speech_timeout' => "I didn't hear anything. Tap the microphone and speak.",
      'error_network' || 'error_network_timeout' || 'error_server' || 'error_server_disconnected' =>
        "Your phone's speech service needs the internet. Check your connection.",
      'error_language_not_supported' || 'error_language_unavailable' =>
        "Your phone can't write down this language. Add it in the phone's settings, under voice typing.",
      _ => "The microphone didn't work this time. Try again, or type the job.",
    };

class PhoneSpeech implements Speech {
  final _engine = SpeechToText();
  Completer<String>? _done;
  String _words = '';

  void _finish([String? error]) => _end(_done, error);

  void _end(Completer<String>? done, [String? error]) {
    if (done == null || done.isCompleted) return;
    if (_words.isEmpty) {
      done.completeError(SpeechProblem(speechWords(error ?? 'error_no_match')));
    } else {
      done.complete(_words); // what was heard counts, even if the service complained afterwards
    }
  }

  @override
  Future<String> listen({required bool turkish, required void Function(String) heard}) async {
    _words = '';
    final ready = await _engine.initialize(
      options: [SpeechToText.androidNoBluetooth], // no permission for nearby devices just for this
    );
    // Set here, not in initialize(): the plugin is one for the whole app and keeps the first listeners it was given,
    // which belong to a screen that may be closed by now.
    _engine.errorListener = (e) => _finish(e.errorMsg);
    _engine.statusListener = (s) {
      if (s != SpeechToText.doneStatus) return;
      final mine = _done;
      // Without words, Android says why right after this: give it a moment, so the reason isn't lost.
      _words.isEmpty ? Timer(const Duration(milliseconds: 500), () => _end(mine)) : _end(mine);
    };
    if (!ready) {
      throw SpeechProblem(speechWords(await _engine.hasPermission ? '' : 'error_permission'));
    }
    final done = _done = Completer<String>();
    await _engine.listen(
      onResult: (r) {
        if (done.isCompleted) return;
        _words = r.recognizedWords.trim();
        heard(_words);
        if (r.finalResult) _finish();
      },
      listenOptions: SpeechListenOptions(
        localeId: turkish ? 'tr_TR' : 'en_US',
        cancelOnError: true,
        listenFor: const Duration(seconds: 60),
        pauseFor: const Duration(seconds: 4),
      ),
    );
    return done.future;
  }

  @override
  Future<void> stop() async {
    final mine = _done; // not a later listening that starts within these two seconds
    await _engine.stop();
    // The last words may still be on their way; if the service stays silent, what was heard so far is the answer.
    Timer(const Duration(seconds: 2), () => _end(mine));
  }
}
