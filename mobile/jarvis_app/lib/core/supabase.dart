// The JARVIS account servers (Supabase) over plain HTTPS — the same calls as
// jarvis/account.py. The values below are public by design; row-level
// security on the server keeps each user's rows theirs.
//
// 15.1.1: two servers with the same setup, Tokyo (main) and Ohio (backup).
// Every account is kept on both, and the app switches when one is down.

import 'dart:convert';

import 'package:http/http.dart' as http;

class Server {
  const Server(this.name, this.url, this.key);
  final String name;
  final String url;
  final String key;
}

const servers = [
  Server('tokyo', 'https://frjrcfzrqmheuhihfpmx.supabase.co', 'sb_publishable_HQ0QeXySV1VVSvneMB6kPw_fsq_2JmK'),
  Server('ohio', 'https://uaxzwhxdeatpderxnhug.supabase.co', 'sb_publishable_ZhQs_ijMsvxIx0-IKWXHFQ_6HW3gOk5'),
];
// Kept for anything that still means "the main server".
final supabaseUrl = servers.first.url;
final supabaseKey = servers.first.key;

class AccountError implements Exception {
  AccountError(this.message);
  final String message;
  @override
  String toString() => message;
}

/// The server didn't answer, or said it's down (maintenance, overload): try the other one.
class ServerDown extends AccountError {
  ServerDown(super.message);
}

bool _isDown(int status) =>
    status == 500 || status == 502 || status == 503 || status == 504 || (status >= 520 && status <= 546);

class Supabase {
  Supabase([Server? server]) : server = server ?? servers.first;
  final Server server;
  String token = '';

  Future<dynamic> _call(String method, String path, {Object? body, String prefer = '', int seconds = 30}) async {
    final headers = {'apikey': server.key, 'Content-Type': 'application/json'};
    if (token.isNotEmpty) headers['Authorization'] = 'Bearer $token';
    if (prefer.isNotEmpty) headers['Prefer'] = prefer;
    final request = http.Request(method, Uri.parse(server.url + path))..headers.addAll(headers);
    if (body != null) request.body = jsonEncode(body);
    http.StreamedResponse reply;
    try {
      reply = await request.send().timeout(Duration(seconds: seconds));
    } catch (e) {
      throw ServerDown("Couldn't reach the JARVIS account server: $e");
    }
    final text = await reply.stream.bytesToString();
    if (reply.statusCode >= 400) {
      var detail = text;
      var ours = false; // one of JARVIS's own functions answering with {"error": ...}
      try {
        final parsed = jsonDecode(text);
        ours = path.startsWith('/functions/') && parsed is Map && parsed.containsKey('error');
        detail = parsed['msg'] ?? parsed['message'] ?? parsed['error_description'] ?? text;
      } catch (_) {}
      if (_isDown(reply.statusCode) && !ours) {
        throw ServerDown('The JARVIS account server is down right now (${reply.statusCode})');
      }
      throw AccountError('$detail (${reply.statusCode})');
    }
    return text.isEmpty ? null : jsonDecode(text);
  }

  Future<void> sendCode(String email, {required bool create}) =>
      _call('POST', '/auth/v1/otp', body: {'email': email, 'create_user': create});

  Future<Map<String, dynamic>> verifyCode(String email, String code) async =>
      Map<String, dynamic>.from(await _call('POST', '/auth/v1/verify', body: {'type': 'email', 'email': email, 'token': code}));

  Future<void> setPassword(String secret) => _call('PUT', '/auth/v1/user', body: {'password': secret});

  Future<Map<String, dynamic>> signIn(String email, String secret) async => Map<String, dynamic>.from(
      await _call('POST', '/auth/v1/token?grant_type=password', body: {'email': email, 'password': secret}));

  Future<Map<String, dynamic>> refresh(String refreshToken) async => Map<String, dynamic>.from(
      await _call('POST', '/auth/v1/token?grant_type=refresh_token', body: {'refresh_token': refreshToken}));

  Future<Map<String, dynamic>?> getProfile(String userId) async {
    final rows = await _call('GET', '/rest/v1/profiles?user_id=eq.$userId&select=*') as List;
    return rows.isEmpty ? null : Map<String, dynamic>.from(rows.first);
  }

  Future<void> putProfile(Map<String, dynamic> row) =>
      _call('POST', '/rest/v1/profiles', body: row, prefer: 'resolution=merge-duplicates');

  Future<List<Map<String, dynamic>>> pull(String since) async {
    var query = '/rest/v1/vault_items?select=*&order=updated_at.asc';
    if (since.isNotEmpty) query += '&updated_at=gt.${Uri.encodeComponent(since)}';
    final rows = await _call('GET', query) as List? ?? [];
    return [for (final r in rows) Map<String, dynamic>.from(r)];
  }

  /// Add rows that aren't there yet. Returns only the ones that were added.
  Future<List<Map<String, dynamic>>> pushNew(List<Map<String, dynamic>> rows) async {
    if (rows.isEmpty) return [];
    final out = await _call('POST', '/rest/v1/vault_items',
        body: rows, prefer: 'resolution=ignore-duplicates,return=representation') as List? ?? [];
    return [for (final r in out) Map<String, dynamic>.from(r)];
  }

  /// Change a row, but only the version this phone has read. Empty when another device was faster.
  Future<List<Map<String, dynamic>>> pushEdit(Map<String, dynamic> row, String seen) async {
    final out = await _call('PATCH', '/rest/v1/vault_items?user_id=eq.${row['user_id']}&kind=eq.${row['kind']}'
        '&item_id=eq.${Uri.encodeComponent('${row['item_id']}')}&updated_at=eq.${Uri.encodeComponent(seen)}',
        body: {'ciphertext': row['ciphertext'], 'nonce': row['nonce'], 'deleted': row['deleted']},
        prefer: 'return=representation') as List? ?? [];
    return [for (final r in out) Map<String, dynamic>.from(r)];
  }

  Future<List<Map<String, dynamic>>> push(List<Map<String, dynamic>> rows) async {
    if (rows.isEmpty) return [];
    final out = await _call('POST', '/rest/v1/vault_items',
        body: rows, prefer: 'resolution=merge-duplicates,return=representation') as List? ?? [];
    return [for (final r in out) Map<String, dynamic>.from(r)];
  }

  /// Delete an item's copy and leave an empty marker, so the other devices delete theirs. Two steps on
  /// purpose: only a new row gets a new updated_at, and devices pull by updated_at.
  Future<List<Map<String, dynamic>>> pushDeleted(String userId, String kind, String itemId) async {
    await _call('DELETE', '/rest/v1/vault_items?user_id=eq.$userId&kind=eq.$kind&item_id=eq.${Uri.encodeComponent(itemId)}');
    return push([{'user_id': userId, 'kind': kind, 'item_id': itemId, 'ciphertext': '', 'nonce': '', 'deleted': true}]);
  }

  // 15.4.21q2: jobs for the PC (supabase/pclink.sql). Rows are encrypted like vault_items.
  Future<List<Map<String, dynamic>>> linkPull(List<String> parts, {String job = ''}) async {
    var query = '/rest/v1/pc_link?select=*,age_seconds&order=updated_at.desc&part=in.(${parts.join(',')})';
    if (job.isNotEmpty) query += '&job_id=eq.${Uri.encodeComponent(job)}';
    final rows = await _call('GET', query, seconds: 40) as List? ?? [];
    return [for (final r in rows) Map<String, dynamic>.from(r)];
  }

  Future<void> linkPush(Map<String, dynamic> row) =>
      _call('POST', '/rest/v1/pc_link', body: row, prefer: 'resolution=merge-duplicates',
          seconds: 90); // a piece of a photo is 1.8 MB, and a phone may be on a slow network

  Future<void> linkDelete(String job) => _call('DELETE', '/rest/v1/pc_link?job_id=eq.${Uri.encodeComponent(job)}');

  /// Delete this account on this server (supabase/delete_account.sql). Needs a sign-in from the last minutes.
  Future<void> deleteAccount() => _call('POST', '/rest/v1/rpc/delete_my_account', body: {});

  /// Copy this account onto this server from the other one (supabase/functions/mirror).
  Future<void> mirror(String tokenElsewhere, String secret) async {
    final saved = token;
    token = ''; // the token is from the other server: it goes in the body, not the header
    try {
      await _call('POST', '/functions/v1/mirror', body: {'token': tokenElsewhere, 'password': secret}, seconds: 40);
    } finally {
      token = saved;
    }
  }
}
