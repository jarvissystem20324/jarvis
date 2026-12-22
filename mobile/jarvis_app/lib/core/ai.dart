// Talking to AI providers with the user's own keys — no JARVIS server in
// between. Every provider here speaks the OpenAI chat format. A mode names the
// models it prefers; anything without a key, or that fails, falls to the next.

import 'dart:convert';

import 'package:http/http.dart' as http;

import 'hardware.dart';

class Provider {
  const Provider(this.name, this.keyName, this.baseUrl, this.model);
  final String name, keyName, baseUrl, model;
}

const providers = {
  'groq': Provider('Groq', 'GROQ_API_KEY', 'https://api.groq.com/openai/v1', 'openai/gpt-oss-120b'),
  'gemini': Provider('Gemini', 'GEMINI_API_KEY', 'https://generativelanguage.googleapis.com/v1beta/openai',
      'gemini-3.5-flash-lite'),
  'inception': Provider('Inception', 'INCEPTION_API_KEY', 'https://api.inceptionlabs.ai/v1', 'mercury-2.5'),
  'openrouter': Provider('OpenRouter', 'OPENROUTER_API_KEY', 'https://openrouter.ai/api/v1', 'openrouter/free'),
  'nvidia': Provider('NVIDIA', 'NVIDIA_API_KEY', 'https://integrate.api.nvidia.com/v1',
      'nvidia/nemotron-3-super-120b-a12b'),
  'mistral': Provider('Mistral', 'MISTRAL_API_KEY', 'https://api.mistral.ai/v1', 'ministral-14b-latest'),
};

class Mode {
  const Mode(this.id, this.label, this.blurb, this.targets);
  final String id, label, blurb;
  final List<(String, String)> targets; // (provider, model)
}

// The same models as the desktop's modes (jarvis/modes.py). Qwen is Low only.
const modes = [
  Mode('low', 'Low', 'Fast and brief', [('groq', 'qwen/qwen3.8-27b')]),
  Mode('mid', 'Mid', 'Balanced, the everyday default', [('inception', 'mercury-2.5'), ('groq', 'openai/gpt-oss-120b')]),
  Mode('high', 'High', 'Thinks it through', [('gemini', 'gemini-3.5-flash-lite'), ('groq', 'openai/gpt-oss-120b')]),
  Mode('max', 'Max', 'Thorough, considers edge cases',
      [('nvidia', 'nvidia/nemotron-3-super-120b-a12b'), ('groq', 'openai/gpt-oss-120b')]),
];

const systemPrompt = 'You are JARVIS, a helpful AI assistant in the JARVIS app on Android. Be direct, warm and '
    'brief; give the answer first. Reply in the language the user writes in (English or Turkish).';

/// The system message for this chat: the prompt, plus checked facts when the
/// newest question is about PC parts, which the models get wrong on their own.
String systemFor(List<Map<String, String>> messages) {
  final mine = [for (final m in messages) if (m['role'] == 'user') m['content'] ?? ''];
  if (mine.isEmpty) return systemPrompt;
  final facts = hardwareFacts(mine.last, mine.sublist(0, mine.length - 1));
  return facts.isEmpty ? systemPrompt : '$systemPrompt\n\n$facts';
}

class Reply {
  Reply(this.text, this.by);
  final String text, by;
}

Future<Reply> ask(List<Map<String, String>> messages, Mode mode, Map<String, String> keys) async {
  final tries = <(String, String)>[
    ...mode.targets,
    for (final e in providers.entries) (e.key, e.value.model),
  ];
  final seen = <String>{};
  final system = systemFor(messages);
  final problems = <String>[];
  for (final (name, model) in tries) {
    final provider = providers[name];
    if (provider == null || !seen.add('$name/$model')) continue;
    final key = keys[provider.keyName] ?? '';
    if (key.isEmpty) continue;
    try {
      final reply = await http
          .post(Uri.parse('${provider.baseUrl}/chat/completions'),
              headers: {'Authorization': 'Bearer $key', 'Content-Type': 'application/json'},
              body: jsonEncode({'model': model, 'messages': [
                {'role': 'system', 'content': system}, ...messages], 'temperature': 0.7}))
          .timeout(const Duration(seconds: 90));
      if (reply.statusCode >= 400) {
        problems.add('${provider.name}: ${reply.statusCode}');
        continue;
      }
      final data = jsonDecode(utf8.decode(reply.bodyBytes));
      final text = '${data['choices']?[0]?['message']?['content'] ?? ''}'.trim();
      if (text.isNotEmpty) return Reply(text, '${provider.name} · $model');
      problems.add('${provider.name}: empty answer');
    } catch (e) {
      problems.add('${provider.name}: ${e.runtimeType}');
    }
  }
  if (keys.isEmpty) {
    throw Exception('Add an API key in Settings (Groq is free: console.groq.com/keys), '
        'or sign in to your JARVIS account to bring your keys from your PC.');
  }
  throw Exception("None of your providers answered: ${problems.join(' · ')}");
}
