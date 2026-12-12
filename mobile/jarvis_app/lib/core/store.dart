// What lives on the phone: API keys and the account in Android's encrypted
// storage (the Keystore), chats as files in the app's private folder — in the
// same format as the desktop's data/chats/*.json, so they sync as they are.

import 'dart:convert';
import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:path_provider/path_provider.dart';

const _secure = FlutterSecureStorage(aOptions: AndroidOptions(encryptedSharedPreferences: true));

const keyNames = [
  'GROQ_API_KEY', 'GEMINI_API_KEY', 'OPENROUTER_API_KEY', 'INCEPTION_API_KEY', 'NVIDIA_API_KEY',
  'MISTRAL_API_KEY', 'OPENAI_API_KEY', 'LLMSRELAY_API_KEY', 'POLLINATIONS_API_KEY',
  // For pictures: Cloudflare's FLUX needs the token and the account ID.
  'CLOUDFLARE_API_TOKEN', 'CLOUDFLARE_ACCOUNT_ID',
];

class Store {
  static Future<Map<String, dynamic>> readJson(String name) async {
    final raw = await _secure.read(key: name);
    if (raw == null || raw.isEmpty) return {};
    try {
      return Map<String, dynamic>.from(jsonDecode(raw));
    } catch (_) {
      return {};
    }
  }

  static Future<void> writeJson(String name, Map<String, dynamic> data) =>
      _secure.write(key: name, value: jsonEncode(data));

  static Future<Map<String, String>> keys() async =>
      (await readJson('keys')).map((k, v) => MapEntry(k, '$v'))..removeWhere((k, v) => v.trim().isEmpty);

  static Future<void> saveKeys(Map<String, String> keys) => writeJson('keys', keys);

  static Future<Directory> _chatsDir() async {
    final dir = Directory('${(await getApplicationSupportDirectory()).path}/chats');
    if (!await dir.exists()) await dir.create(recursive: true);
    return dir;
  }

  static String slug(String name) {
    final s = name.toLowerCase().replaceAll(RegExp(r'[^a-z0-9\-_]+'), '-').replaceAll(RegExp(r'^-+|-+$'), '');
    return s.isEmpty ? 'chat' : (s.length > 60 ? s.substring(0, 60) : s);
  }

  static Future<List<Map<String, dynamic>>> chats() async {
    final out = <Map<String, dynamic>>[];
    await for (final file in (await _chatsDir()).list()) {
      if (file is File && file.path.endsWith('.json')) {
        try {
          final data = Map<String, dynamic>.from(jsonDecode(await file.readAsString()));
          data['_id'] = file.uri.pathSegments.last.replaceAll('.json', '');
          out.add(data);
        } catch (_) {}
      }
    }
    out.sort((a, b) => '${b['saved'] ?? ''}'.compareTo('${a['saved'] ?? ''}'));
    return out;
  }

  static Future<void> writeChat(String id, Map<String, dynamic>? data) async {
    if (!RegExp(r'^[\w\-]{1,120}$').hasMatch(id)) return;
    final file = File('${(await _chatsDir()).path}/$id.json');
    if (data == null) {
      if (await file.exists()) await file.delete();
      return;
    }
    final clean = Map<String, dynamic>.from(data)..remove('_id');
    await file.writeAsString(jsonEncode(clean));
  }
}
