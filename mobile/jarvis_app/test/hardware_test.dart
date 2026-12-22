// 15.2: the phone knows the same PC parts as the desktop, and adds them only
// to questions about hardware. hardware_cases.json holds the desktop's answers.

import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis_app/core/ai.dart';
import 'package:jarvis_app/core/hardware.dart';

void main() {
  test('picks the same facts as the desktop app', () {
    final cases = jsonDecode(File('test/hardware_cases.json').readAsStringSync()) as List;
    expect(cases.length, greaterThan(30));
    for (final c in cases) {
      expect(hardwareTopicsWithHistory(c['text'] as String, List<String>.from(c['earlier'] as List)), c['topics'],
          reason: '${c['text']}');
    }
  });

  test('a hardware question gets the facts in its system message', () {
    final text = systemFor([
      {'role': 'user', 'content': 'how much memory does the RTX 5090 have?'}
    ]);
    expect(text, startsWith(systemPrompt));
    expect(text, contains('RTX 5090 32 GB'));
    expect(text, isNot(contains('Ryzen 7 9850X3D')));
  });

  test('a follow-up still knows which parts it is about', () {
    final text = systemFor([
      {'role': 'user', 'content': 'RTX 5070 or RX 9070 XT?'},
      {'role': 'assistant', 'content': 'The RX 9070 XT.'},
      {'role': 'user', 'content': 'and which is cheaper?'},
    ]);
    expect(text, contains('RX 9070 XT 16 GB'));
  });

  test('other questions send nothing extra', () {
    expect(systemFor([{'role': 'user', 'content': 'what is the capital of France?'}]), systemPrompt);
    expect(systemFor([]), systemPrompt);
  });
}
