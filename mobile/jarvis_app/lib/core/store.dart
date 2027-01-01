// What lives on the phone: API keys and the account in Android's encrypted
// storage (the Keystore), chats as files in the app's private folder — in the
// same format as the desktop's data/chats/*.json, so they sync as they are.

import 'dart:convert';
import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:path_provider/path_provider.dart';

import 'crypto.dart' show digest;
import 'join.dart';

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
    if (data == null) return deleteChat(id);
    if (!_goodId(id)) return;
    final file = File('${(await _chatsDir()).path}/$id.json');
    final clean = Map<String, dynamic>.from(data)..remove('_id');
    await file.writeAsString(jsonEncode(clean));
  }

  static Future<Map<String, dynamic>?> readChat(String id) async {
    if (!_goodId(id)) return null;
    try {
      return Map<String, dynamic>.from(
          jsonDecode(await File('${(await _chatsDir()).path}/$id.json').readAsString()));
    } catch (_) {
      return null;
    }
  }

  /// Bring a chat from the account into this phone's copy without losing a message. [synced] is its digest when it
  /// was last the same here and there. Returns the digest to remember; when it isn't this phone's own, the sync
  /// sends the joined chat back up.
  static Future<String> receiveChat(String id, Map<String, dynamic> remote, String? synced) async {
    final theirs = await digest(remote);
    final local = await readChat(id);
    if (local == null || (local['messages'] as List? ?? []).isEmpty) {
      await writeChat(id, remote);
      return theirs;
    }
    final mine = await digest(local);
    if (theirs == mine || theirs == synced) return theirs; // the same, or nothing new there: ours goes up
    final unchanged = mine == synced;
    final newer = !unchanged && '${local['saved'] ?? ''}'.compareTo('${remote['saved'] ?? ''}') > 0 ? local : remote;
    final older = identical(newer, remote) ? local : remote;
    final messages = unchanged
        ? follow(local['messages'], remote['messages'])
        : join(local['messages'], remote['messages']);
    final result = {...newer, 'messages': messages};
    if (identical(newer, remote)) {
      for (final field in ['summary', 'instructions']) {
        if ('${result[field] ?? ''}'.isEmpty) result[field] = older[field] ?? '';
      }
    }
    final own = await digest(result);
    if (own != mine) await writeChat(id, result);
    // Nothing here that they don't have, apart from the old beginning: no need to send it back.
    final rest = {...result}..remove('messages'), theirRest = {...remote}..remove('messages');
    final same = jsonEncode(rest) == jsonEncode(theirRest) && endsWith(messages, remote['messages']);
    return same ? own : theirs;
  }

  // Letters of every language: a chat called "Gezi planı" on the PC is "gezi-planı" here.
  static bool _goodId(String id) => RegExp(r'^[\p{L}\p{N}_\-]{1,120}$', unicode: true).hasMatch(id);

  // 16.0.3: chats deleted on purpose, so the next sync deletes their copies too. Never guessed from a missing file.
  static Future<File> _deletedFile() async =>
      File('${(await getApplicationSupportDirectory()).path}/deleted-chats.json');

  /// {chat id: {digest, saved, at}}
  static Future<Map<String, Map<String, dynamic>>> deletedChats() async {
    try {
      final data = Map<String, dynamic>.from(jsonDecode(await (await _deletedFile()).readAsString()));
      return {for (final e in data.entries) if (e.value is Map) e.key: Map<String, dynamic>.from(e.value)};
    } catch (_) {
      return {};
    }
  }

  /// Delete a chat and remember it. [at]: the server's time for it, when another device deleted the chat.
  static Future<void> deleteChat(String id, {String at = ''}) async {
    if (!_goodId(id)) return;
    final file = File('${(await _chatsDir()).path}/$id.json');
    final notes = await deletedChats();
    final note = notes.remove(id) ?? <String, dynamic>{};
    try {
      final chat = Map<String, dynamic>.from(jsonDecode(await file.readAsString()));
      note['digest'] = await digest(chat);
      note['saved'] = '${chat['saved'] ?? ''}';
    } catch (_) {/* no file here, or an unreadable one: the server's time is enough */}
    if (at.compareTo('${note['at'] ?? ''}') > 0) note['at'] = at;
    notes[id] = note;
    final keep = notes.entries.skip(notes.length > 1000 ? notes.length - 1000 : 0);
    await (await _deletedFile()).writeAsString(jsonEncode(Map.fromEntries(keep)));
    if (await file.exists()) await file.delete();
  }
}
