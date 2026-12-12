// The JARVIS account on the phone — the same flows as on Windows:
// sign up (email → code → password → recovery code), sign in, forgot password,
// and newest-wins sync where a key set on this phone is never replaced.

import 'dart:async';

import 'crypto.dart';
import 'store.dart';
import 'supabase.dart';

const _label = 'jarvis-data-key-v1';
final _email = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$');

void checkPassword(String password) {
  if (password.length < 10) throw AccountError('Use at least 10 characters for your JARVIS password.');
  if (password.toLowerCase() == password && RegExp(r'^[a-z]+$').hasMatch(password)) {
    throw AccountError('Mix in a capital letter, a number or a symbol.');
  }
}

class Account {
  Account(this.api, this.state);
  final Supabase api;
  Map<String, dynamic> state;

  static Future<Account> load() async => Account(Supabase(), await Store.readJson('account'));

  bool get signedIn => (state['user_id'] ?? '').toString().isNotEmpty && (state['data_key'] ?? '').toString().isNotEmpty;
  String get email => '${state['email'] ?? ''}';

  Future<void> _save() => Store.writeJson('account', state);

  void _session(Map<String, dynamic> session) {
    final user = Map<String, dynamic>.from(session['user'] ?? {});
    state['user_id'] = user['id'] ?? state['user_id'];
    state['access_token'] = session['access_token'] ?? '';
    state['refresh_token'] = session['refresh_token'] ?? '';
    final seconds = (session['expires_in'] ?? 3600) as num;
    state['expires_at'] = DateTime.now().millisecondsSinceEpoch ~/ 1000 + seconds.toInt() - 60;
    api.token = state['access_token'];
  }

  Future<void> startSignUp(String email) async {
    email = email.trim().toLowerCase();
    if (!_email.hasMatch(email)) throw AccountError("That doesn't look like an email address.");
    await api.sendCode(email, create: true);
    state = {'email': email, 'pending': 'sign_up'};
    await _save();
  }

  Future<void> confirmCode(String code) async {
    final digits = code.replaceAll(RegExp(r'\D'), '');
    if (digits.length < 6) throw AccountError('The code is the 6 digits in the email.');
    _session(await api.verifyCode(email, digits));
    await _save();
  }

  Future<Map<String, dynamic>> _profileRow(List<int> enc, List<int> dataKey, String recovery) async {
    final salt = randomBytes(16);
    return {
      'user_id': state['user_id'], 'kdf': 'argon2id-v1',
      'wrapped_key_password': await wrap(enc, dataKey, _label),
      'wrapped_key_recovery': await wrap(await recoveryKey(recovery, salt), dataKey, _label),
      'recovery_salt': b64(salt),
    };
  }

  /// Finish signing up; returns the recovery code (show it once).
  Future<String> createPassword(String password) async {
    checkPassword(password);
    final keys = await derive(email, password);
    await api.setPassword(keys.auth);
    final dataKey = randomBytes(32);
    final recovery = newRecoveryCode();
    await api.putProfile(await _profileRow(keys.enc, dataKey, recovery));
    state['data_key'] = b64(dataKey);
    state['pending'] = '';
    await _save();
    return recovery;
  }

  Future<void> signIn(String email, String password) async {
    email = email.trim().toLowerCase();
    final keys = await derive(email, password);
    state = {'email': email};
    try {
      _session(await api.signIn(email, keys.auth));
    } on AccountError catch (e) {
      throw AccountError(e.message.contains('400') ? 'Wrong email or password.' : e.message);
    }
    final profile = await api.getProfile(state['user_id']);
    if (profile == null) throw AccountError('This account has no sync data yet. Finish signing up first.');
    try {
      state['data_key'] = b64(await unwrap(keys.enc, profile['wrapped_key_password'], _label));
    } catch (_) {
      throw AccountError('The password opened the account but not its data. Use your recovery code.');
    }
    await _save();
  }

  Future<void> startReset(String email) async {
    email = email.trim().toLowerCase();
    await api.sendCode(email, create: false);
    state = {'email': email, 'pending': 'reset'};
    await _save();
  }

  Future<String> finishReset(String recovery, String newPassword) async {
    checkPassword(newPassword);
    final profile = await api.getProfile(state['user_id']);
    if (profile == null) throw AccountError('No sync data on this account.');
    List<int> dataKey;
    try {
      dataKey = await unwrap(await recoveryKey(recovery, unb64(profile['recovery_salt'])),
          profile['wrapped_key_recovery'], _label);
    } catch (_) {
      throw AccountError("That recovery code doesn't match.");
    }
    final keys = await derive(email, newPassword);
    await api.setPassword(keys.auth);
    final fresh = newRecoveryCode();
    await api.putProfile(await _profileRow(keys.enc, dataKey, fresh));
    state['data_key'] = b64(dataKey);
    state['pending'] = '';
    await _save();
    return fresh;
  }

  Future<void> signOut() async {
    state = {};
    await _save();
  }

  Future<void> _fresh() async {
    final now = DateTime.now().millisecondsSinceEpoch ~/ 1000;
    if ((state['expires_at'] ?? 0) > now) {
      api.token = state['access_token'] ?? '';
      return;
    }
    if ((state['refresh_token'] ?? '').toString().isEmpty) throw AccountError('Signed out: sign in again.');
    _session(await api.refresh(state['refresh_token']));
    await _save();
  }

  /// Pull what changed elsewhere, push what changed here. Newest wins.
  Future<(int, int)> sync() async {
    if (!signedIn) throw AccountError('Sign in to sync.');
    await _fresh();
    final key = unb64(state['data_key']);
    final hashes = Map<String, dynamic>.from(state['hashes'] ?? {});
    var pulled = 0;
    for (final row in await api.pull('${state['last_pull'] ?? ''}')) {
      final kind = '${row['kind']}', id = '${row['item_id']}';
      Object? payload;
      try {
        payload = row['deleted'] == true ? null : await openItem(key, kind, id, row['ciphertext'], row['nonce']);
      } catch (_) {
        continue; // not readable with this key: never trusted
      }
      if (kind == 'chat') {
        await Store.writeChat(id, payload == null ? null : Map<String, dynamic>.from(payload as Map));
      } else if (kind == 'keys' && payload is Map) {
        final mine = await Store.keys();
        final merged = <String, String>{
          for (final e in payload.entries) if (keyNames.contains(e.key)) '${e.key}': '${e.value}',
          ...mine, // a key set on this phone is never replaced
        };
        await Store.saveKeys(merged);
        payload = merged;
      }
      hashes['$kind:$id'] = await digest(payload);
      final at = '${row['updated_at'] ?? ''}';
      if (at.compareTo('${state['last_pull'] ?? ''}') > 0) state['last_pull'] = at;
      pulled++;
    }
    final rows = <Map<String, dynamic>>[];
    final local = <(String, String, Object)>[
      for (final chat in await Store.chats()) ('chat', '${chat['_id']}', Map<String, dynamic>.from(chat)..remove('_id')),
    ];
    final keys = await Store.keys();
    if (keys.isNotEmpty) local.add(('keys', 'keys', keys));
    for (final (kind, id, payload) in local) {
      final d = await digest(payload);
      if (hashes['$kind:$id'] == d) continue;
      final (ciphertext, nonce) = await sealItem(key, kind, id, payload);
      rows.add({'user_id': state['user_id'], 'kind': kind, 'item_id': id, 'ciphertext': ciphertext,
                'nonce': nonce, 'deleted': false});
      hashes['$kind:$id'] = d;
    }
    for (final row in await api.push(rows)) {
      final at = '${row['updated_at'] ?? ''}';
      if (at.compareTo('${state['last_pull'] ?? ''}') > 0) state['last_pull'] = at;
    }
    state['hashes'] = hashes;
    state['last_sync_at'] = DateTime.now().millisecondsSinceEpoch ~/ 1000;
    await _save();
    return (pulled, rows.length);
  }
}
