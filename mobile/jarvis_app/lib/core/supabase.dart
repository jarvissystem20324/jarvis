// The JARVIS account server (Supabase) over plain HTTPS — the same calls as
// jarvis/account.py. Both values below are public by design; row-level
// security on the server keeps each user's rows theirs.

import 'dart:convert';

import 'package:http/http.dart' as http;

const supabaseUrl = 'https://frjrcfzrqmheuhihfpmx.supabase.co';
const supabaseKey = 'sb_publishable_HQ0QeXySV1VVSvneMB6kPw_fsq_2JmK';

class AccountError implements Exception {
  AccountError(this.message);
  final String message;
  @override
  String toString() => message;
}

class Supabase {
  String token = '';

  Future<dynamic> _call(String method, String path, {Object? body, String prefer = ''}) async {
    final headers = {'apikey': supabaseKey, 'Content-Type': 'application/json'};
    if (token.isNotEmpty) headers['Authorization'] = 'Bearer $token';
    if (prefer.isNotEmpty) headers['Prefer'] = prefer;
    final request = http.Request(method, Uri.parse(supabaseUrl + path))..headers.addAll(headers);
    if (body != null) request.body = jsonEncode(body);
    http.StreamedResponse reply;
    try {
      reply = await request.send().timeout(const Duration(seconds: 30));
    } catch (e) {
      throw AccountError("Couldn't reach the JARVIS account server: $e");
    }
    final text = await reply.stream.bytesToString();
    if (reply.statusCode >= 400) {
      var detail = text;
      try {
        final parsed = jsonDecode(text);
        detail = parsed['msg'] ?? parsed['message'] ?? parsed['error_description'] ?? text;
      } catch (_) {}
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

  Future<List<Map<String, dynamic>>> push(List<Map<String, dynamic>> rows) async {
    if (rows.isEmpty) return [];
    final out = await _call('POST', '/rest/v1/vault_items',
        body: rows, prefer: 'resolution=merge-duplicates,return=representation') as List? ?? [];
    return [for (final r in out) Map<String, dynamic>.from(r)];
  }
}
