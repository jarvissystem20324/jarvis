// The JARVIS account on the phone — the same flows as on Windows:
// sign up (email → code → password → recovery code), sign in, forgot password,
// and newest-wins sync where a key set on this phone is never replaced.
//
// 15.1.1: two servers (Tokyo and Ohio). The account is kept on both (the mirror
// function), the phone is signed in on both, sync reaches both, and when one
// server is down every call switches to the other — as jarvis/account.py does.

import 'dart:async';

import 'package:flutter/foundation.dart' show visibleForTesting;

import 'crypto.dart';
import 'store.dart';
import 'supabase.dart';

const _label = 'jarvis-data-key-v1';
final _email = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$');
// What one server's session is made of; the other server's is kept in state['mirror'].
const _sessionFields = ['user_id', 'access_token', 'refresh_token', 'expires_at', 'last_pull', 'hashes', 'seen', 'resynced'];
const _mirrorRetrySeconds = 3600;
const _downSkipSeconds = 300;

int _now() => DateTime.now().millisecondsSinceEpoch ~/ 1000;

void checkPassword(String password) {
  if (password.length < 10) throw AccountError('Use at least 10 characters for your JARVIS password.');
  if (password.toLowerCase() == password && RegExp(r'^[a-z]+$').hasMatch(password)) {
    throw AccountError('Mix in a capital letter, a number or a symbol.');
  }
}

/// The PC says it is on every 20 seconds; after this long without a word it counts as off.
const pcGoneSeconds = 60;

const deleteNotNow = "Nothing was deleted: your account is on two JARVIS servers and one of them isn't answering. "
    'Try again in a few minutes.';
const deleteUnfinished = 'Your account is only partly deleted: one JARVIS server stopped answering. '
    'Delete it again in a few minutes to finish.';

/// The PC that is on. [photos]: its JARVIS (17.0 or newer) can take photos with a job.
class PcHere {
  PcHere(this.name, {this.photos = false});
  final String name;
  final bool photos;

  factory PcHere.fromRow(Map row) => PcHere('${row['name'] ?? 'Your PC'}',
      photos: row['can'] is List && (row['can'] as List).contains('photo'));
}

class Account {
  /// [apis]: one Supabase per server name, main server first.
  Account(this.apis, this.state);
  final Map<String, Supabase> apis;
  Map<String, dynamic> state;

  static Future<Account> load() async =>
      Account({for (final s in servers) s.name: Supabase(s)}, await Store.readJson('account'));

  bool get signedIn => (state['user_id'] ?? '').toString().isNotEmpty && (state['data_key'] ?? '').toString().isNotEmpty;
  String get email => '${state['email'] ?? ''}';

  // --- which server ----------------------------------------------------------------------------

  List<String> get _names => apis.keys.toList();
  String get serverName {
    final name = '${state['server'] ?? ''}';
    return apis.containsKey(name) ? name : _names.first;
  }

  Supabase get api => apis[serverName]!;
  String? get _other => _names.where((n) => n != serverName).firstOrNull;
  bool get backupReady => '${(state['mirror'] as Map?)?['refresh_token'] ?? ''}'.isNotEmpty;

  /// Make the other server's session the active one. False when there is none.
  bool switchServer() {
    final mirror = Map<String, dynamic>.from(state['mirror'] as Map? ?? {});
    if ('${mirror['refresh_token'] ?? ''}'.isEmpty || !apis.containsKey(mirror['server'])) return false;
    final current = <String, dynamic>{for (final f in _sessionFields) if (state.containsKey(f)) f: state[f]};
    current['server'] = serverName;
    for (final f in _sessionFields) {
      state.remove(f);
    }
    for (final f in _sessionFields) {
      if (mirror.containsKey(f)) state[f] = mirror[f];
    }
    state['server'] = mirror['server'];
    state['mirror'] = current;
    return true;
  }

  /// Run [call]; if its server is down and the account is on the other one too, switch and run it again.
  Future<T> _failover<T>(Future<T> Function() call) async {
    try {
      return await call();
    } on ServerDown {
      final down = Map<String, dynamic>.from(state['down'] as Map? ?? {});
      down[serverName] = _now();
      state['down'] = down;
      if (!switchServer()) rethrow;
      await _save();
      return await call();
    }
  }

  /// Before signing in: the main server, or the next one if it's down. Remembers which answered.
  Future<T> _firstAnswering<T>(Future<T> Function(Supabase api) call) async {
    for (final name in _names) {
      try {
        final result = await call(apis[name]!);
        state['server'] = name;
        return result;
      } on ServerDown {
        continue;
      }
    }
    throw ServerDown('No JARVIS account server is answering right now. Check your internet, or try again in a few minutes.');
  }

  // User ids deleted while the app is open: a sync that was already waiting must not write that sign-in back.
  static final _deleted = <String>{};
  @visibleForTesting
  static void forgetDeleted() => _deleted.clear();

  Future<void> _save() {
    if (_deleted.contains(state['user_id'])) state = {};
    return Store.writeJson('account', state);
  }

  void _session(Map<String, dynamic> session) {
    final user = Map<String, dynamic>.from(session['user'] ?? {});
    state['user_id'] = user['id'] ?? state['user_id'];
    state['access_token'] = session['access_token'] ?? '';
    state['refresh_token'] = session['refresh_token'] ?? '';
    final seconds = (session['expires_in'] ?? 3600) as num;
    state['expires_at'] = _now() + seconds.toInt() - 60;
    api.token = state['access_token'];
  }

  /// Put the account on the other server too and sign in there. Best effort: never throws.
  Future<bool> mirrorNow() async {
    final other = _other;
    final secret = '${state['auth_key'] ?? ''}';
    state['mirror_tried'] = _now();
    if (other == null || secret.isEmpty || !signedIn) return false;
    try {
      await _fresh();
      await apis[other]!.mirror('${state['access_token']}', secret);
      final session = await apis[other]!.signIn(email, secret);
      final old = Map<String, dynamic>.from(state['mirror'] as Map? ?? {});
      final same = old['server'] == other;
      state['mirror'] = {
        'server': other,
        'user_id': (session['user'] as Map?)?['id'] ?? '',
        'access_token': session['access_token'] ?? '',
        'refresh_token': session['refresh_token'] ?? '',
        'expires_at': _now() + ((session['expires_in'] ?? 3600) as num).toInt() - 60,
        'last_pull': same ? old['last_pull'] ?? '' : '',
        'hashes': same ? old['hashes'] ?? {} : {},
      };
      state.remove('mirror_error');
      await _save();
      return true;
    } catch (e) {
      state['mirror_error'] = '$e';
      await _save();
      return false;
    }
  }

  Future<void> _ensureMirror() async {
    if (backupReady || '${state['auth_key'] ?? ''}'.isEmpty || _other == null) return;
    if (_now() - ((state['mirror_tried'] ?? 0) as num).toInt() >= _mirrorRetrySeconds) await mirrorNow();
  }

  // --- sign up, sign in, reset -------------------------------------------------------------------

  Future<void> startSignUp(String email) async {
    email = email.trim().toLowerCase();
    if (!_email.hasMatch(email)) throw AccountError("That doesn't look like an email address.");
    state = {'email': email, 'pending': 'sign_up'};
    await _firstAnswering((api) => api.sendCode(email, create: true));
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
    state['auth_key'] = keys.auth;
    await _save();
    await mirrorNow();
    return recovery;
  }

  Future<void> signIn(String email, String password) async {
    email = email.trim().toLowerCase();
    final keys = await derive(email, password);
    state = {'email': email};
    // Each server in turn: one that's down is skipped, and a wrong password on one is checked on the
    // other too (an account made while the main server was down is on the backup first).
    Map<String, dynamic>? session;
    var wrong = false, down = false;
    AccountError? other;
    for (final name in _names) {
      try {
        session = await apis[name]!.signIn(email, keys.auth);
        state['server'] = name;
        break;
      } on ServerDown {
        down = true;
      } on AccountError catch (e) {
        if (e.message.contains('400')) {
          wrong = true;
        } else {
          other ??= e;
        }
      }
    }
    if (session == null) {
      if (wrong && down) {
        throw AccountError("Wrong email or password — or this account is on the JARVIS server that's down "
            'right now. Try again in a few minutes.');
      }
      if (wrong) throw AccountError('Wrong email or password.');
      if (other != null) throw other;
      throw ServerDown('No JARVIS account server is answering right now. Check your internet, or try again in a few minutes.');
    }
    _session(session);
    final profile = await api.getProfile(state['user_id']);
    if (profile == null) throw AccountError('This account has no sync data yet. Finish signing up first.');
    try {
      state['data_key'] = b64(await unwrap(keys.enc, profile['wrapped_key_password'], _label));
    } catch (_) {
      throw AccountError('The password opened the account but not its data. Use your recovery code.');
    }
    state['auth_key'] = keys.auth;
    await _save();
    await mirrorNow();
  }

  Future<void> startReset(String email) async {
    email = email.trim().toLowerCase();
    state = {'email': email, 'pending': 'reset'};
    await _firstAnswering((api) => api.sendCode(email, create: false));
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
    state['auth_key'] = keys.auth;
    await _save();
    await mirrorNow(); // the backup gets the new password too
    return fresh;
  }

  Future<void> signOut() async {
    state = {};
    await _save();
  }

  /// Delete this account on every JARVIS server, for good, then forget it here. Chats and keys on the phone
  /// stay, as after signing out. Nothing is deleted unless every server answers.
  Future<void> deleteAccount(String password) => _alone(() async {
        if (!signedIn) throw AccountError('Sign in first.');
        final mail = email, current = serverName, secret = (await derive(email, password)).auth;
        final sessions = <String, Map<String, dynamic>>{};
        try {
          sessions[current] = await apis[current]!.signIn(mail, secret);
        } on ServerDown {
          throw AccountError(deleteNotNow);
        } on AccountError catch (e) {
          if (e.message.contains('400')) throw AccountError('Wrong password. Nothing was deleted.');
          rethrow;
        }
        final others = [for (final n in _names) if (n != current) n];
        for (final name in others) {
          sessions[name] = await _sessionForDelete(apis[name]!, mail, secret, '${sessions[current]!['access_token']}');
        }
        // The server this phone is on goes last: if something stops halfway, the password still works
        // here and deleting again finishes the job.
        var some = false;
        for (final name in [...others, current]) {
          final server = apis[name]!..token = '${sessions[name]!['access_token'] ?? ''}';
          try {
            await server.deleteAccount();
          } on AccountError catch (e) {
            if (!await _gone(server, mail, secret)) {
              if (some) throw AccountError(deleteUnfinished);
              if (e is ServerDown) throw AccountError(deleteNotNow);
              rethrow;
            }
          }
          some = true;
        }
        for (final s in sessions.values) {
          final id = '${(s['user'] as Map?)?['id'] ?? ''}';
          if (id.isNotEmpty) _deleted.add(id);
        }
        state = {};
        await _save();
      });

  /// A fresh sign-in on the other server. If the account isn't there, or still has an older password, the
  /// mirror first copies the account over: a copy left behind would be worse than one deleted twice.
  static Future<Map<String, dynamic>> _sessionForDelete(Supabase server, String mail, String secret, String token) async {
    try {
      return await server.signIn(mail, secret);
    } on ServerDown {
      throw AccountError(deleteNotNow);
    } on AccountError catch (e) {
      if (!e.message.contains('400')) rethrow;
    }
    try {
      await server.mirror(token, secret);
      return await server.signIn(mail, secret);
    } on AccountError {
      throw AccountError(deleteNotNow);
    }
  }

  /// Deleted after all, and only the answer got lost?
  static Future<bool> _gone(Supabase server, String mail, String secret) async {
    try {
      await server.signIn(mail, secret);
      return false;
    } on ServerDown {
      return false;
    } on AccountError catch (e) {
      return e.message.contains('400');
    }
  }

  Future<void> _fresh() async {
    if (((state['expires_at'] ?? 0) as num) > _now()) {
      api.token = state['access_token'] ?? '';
      return;
    }
    if ((state['refresh_token'] ?? '').toString().isEmpty) throw AccountError('Signed out: sign in again.');
    _session(await api.refresh(state['refresh_token']));
    await _save();
  }

  // --- sync ------------------------------------------------------------------------------------

  /// Pull what changed elsewhere, push what changed here. Newest wins.
  /// On both servers, so whichever one the next device reaches has everything.
  Future<(int, int)> sync() => _alone(_syncBoth);

  // A sync and the PC screen both use the saved sign-in: one at a time, or the one that saves last
  // would keep a sign-in the server has already replaced.
  static Future<void> _last = Future.value();

  /// For tests: every screen test has its own clock, and can't wait for a request made under another one.
  @visibleForTesting
  static void newQueue() => _last = Future.value();

  static Future<T> _alone<T>(Future<T> Function() work) {
    final result = _last.then((_) => work());
    _last = result.then((_) {}, onError: (_) {});
    return result;
  }

  // --- jobs for the PC (core/pclink.dart) ---------------------------------------------------------

  Future<T> _link<T>(Future<T> Function() work) => _alone(() async {
        final saved = await Store.readJson('account'); // a sync may have renewed the sign-in since we loaded
        if (saved['data_key'] == state['data_key'] && saved['data_key'] != null) state = saved;
        if (!signedIn) throw AccountError('Sign in to your JARVIS account first.');
        return _failover(() async {
          await _fresh();
          return work();
        });
      });

  Future<void> linkPush(String job, String part, Object payload) => _link(() async {
        final (ciphertext, nonce) = await sealItem(unb64(state['data_key']), 'pc-$part', job, payload);
        await api.linkPush({'user_id': state['user_id'], 'job_id': job, 'part': part, 'ciphertext': ciphertext,
                            'nonce': nonce});
      });

  /// {job, part, age, payload}, newest first. Rows not written with this account's key are left out.
  Future<List<Map<String, dynamic>>> linkPull(List<String> parts, {String job = ''}) =>
      _link(() => _linkRows(parts, job));

  Future<List<Map<String, dynamic>>> _linkRows(List<String> parts, String job) async {
    final key = unb64(state['data_key']);
    final out = <Map<String, dynamic>>[];
    for (final row in await api.linkPull(parts, job: job)) {
      try {
        final payload = await openItem(key, 'pc-${row['part']}', '${row['job_id']}', row['ciphertext'], row['nonce']);
        out.add({'job': '${row['job_id']}', 'part': '${row['part']}', 'age': (row['age_seconds'] ?? 0) as num,
                 'payload': Map<String, dynamic>.from(payload as Map)});
      } catch (_) {/* not ours to read */}
    }
    return out;
  }

  Future<void> linkDelete(String job) => _link(() => api.linkDelete(job));

  /// The name of the PC that is on right now, or null. The PC may be on the other server: look there too, and
  /// stay on the one where it is.
  Future<PcHere?> findPc() => _link(() async {
        final here = await _pcHere();
        if (here != null || !backupReady) return here;
        if (!switchServer()) return null;
        PcHere? there;
        try {
          await _fresh();
          there = await _pcHere();
        } on AccountError {
          there = null;
        }
        if (there == null) switchServer();
        await _save();
        return there;
      });

  Future<PcHere?> _pcHere() async {
    for (final row in await _linkRows(['here'], 'pc')) {
      if ((row['age'] as num) <= pcGoneSeconds) return PcHere.fromRow(row['payload'] as Map);
    }
    return null;
  }

  Future<(int, int)> _syncBoth() async {
    final result = await _failover(_syncOne);
    await _ensureMirror();
    final otherName = '${(state['mirror'] as Map?)?['server'] ?? ''}';
    final downAt = ((state['down'] as Map?)?[otherName] ?? 0) as num;
    if (backupReady && _now() - downAt.toInt() >= _downSkipSeconds) {
      var switched = false;
      try {
        switched = switchServer();
        if (switched) await _syncOne();
      } on AccountError catch (e) {
        state['mirror_error'] = e.message;
        if (e is ServerDown) {
          final down = Map<String, dynamic>.from(state['down'] as Map? ?? {});
          down[serverName] = _now();
          state['down'] = down;
        }
      } finally {
        if (switched) switchServer(); // back to the server we were on
        await _save();
      }
    }
    return result;
  }

  Future<(int, int)> _syncOne() async {
    if (!signedIn) throw AccountError('Sign in to sync.');
    await _fresh();
    var pulled = 0, pushed = 0;
    for (var i = 0; i < 3; i++) {
      final (got, sent, clash) = await _round();
      pulled += got;
      pushed += sent;
      if (!clash) break; // else another device saved the same chat just now: join and try again
    }
    return (pulled, pushed);
  }

  Future<(int, int, bool)> _round() async {
    final key = unb64(state['data_key']);
    final hashes = Map<String, dynamic>.from(state['hashes'] ?? {});
    final seen = Map<String, dynamic>.from(state['seen'] ?? {});
    final nothing = await digest(null);
    var pulled = 0, pushed = 0, clash = false;
    // 16.0.4: once, everything. Before, edits of a chat never showed up as new here.
    final incoming = await api.pull(state['resynced'] == true ? '${state['last_pull'] ?? ''}' : '');
    final gone = await Store.deletedChats();
    for (final row in incoming) {
      final kind = '${row['kind']}', id = '${row['item_id']}', at = '${row['updated_at'] ?? ''}';
      final slot = '$kind:$id', before = hashes[slot] as String?;
      seen[slot] = at;
      Object? payload;
      try {
        payload = row['deleted'] == true ? null : await openItem(key, kind, id, row['ciphertext'], row['nonce']);
      } catch (_) {
        continue; // not readable with this key: never trusted
      }
      if (kind == 'chat' && payload == null) {
        // Deleted on another device. A chat changed here since the last sync stays, and goes back up.
        final here = await Store.readChat(id);
        if (here == null || await digest(here) == before) await Store.deleteChat(id, at: at);
        hashes[slot] = nothing;
      } else if (kind == 'chat') {
        final chat = Map<String, dynamic>.from(payload as Map);
        final theirs = await digest(payload);
        hashes[slot] = gone.containsKey(id) && _staysDeleted(gone[id]!, chat, theirs, before, at)
            ? theirs
            : await Store.receiveChat(id, chat, before);
      } else {
        if (kind == 'keys' && payload is Map) {
          final mine = await Store.keys();
          final merged = <String, String>{
            for (final e in payload.entries) if (keyNames.contains(e.key)) '${e.key}': '${e.value}',
            ...mine, // a key set on this phone is never replaced
          };
          await Store.saveKeys(merged);
          payload = merged;
        }
        hashes[slot] = await digest(payload);
      }
      if (at.compareTo('${state['last_pull'] ?? ''}') > 0) state['last_pull'] = at;
      if (hashes[slot] != before) pulled++;
    }
    state['resynced'] = true;
    final present = <String>{}, digests = <String, String>{}, saved = <String, Map<String, dynamic>>{};
    final fresh = <Map<String, dynamic>>[], edits = <Map<String, dynamic>>[];
    final local = <(String, String, Object)>[
      for (final chat in await Store.chats()) ('chat', '${chat['_id']}', Map<String, dynamic>.from(chat)..remove('_id')),
    ];
    final keys = await Store.keys();
    if (keys.isNotEmpty) local.add(('keys', 'keys', keys));
    for (final (kind, id, payload) in local) {
      final slot = '$kind:$id';
      digests[slot] = await digest(payload);
      if (kind == 'chat') present.add(id);
      if (hashes[slot] == digests[slot]) continue;
      final (ciphertext, nonce) = await sealItem(key, kind, id, payload);
      (seen.containsKey(slot) ? edits : fresh).add({'user_id': state['user_id'], 'kind': kind, 'item_id': id,
        'ciphertext': ciphertext, 'nonce': nonce, 'deleted': false});
    }
    // Never over something this phone hasn't read: a new row only if there is none, an edit only of the version seen.
    // last_pull doesn't move here, or a change another device made in between would be skipped.
    for (final row in await api.pushNew(fresh)) {
      saved['${row['kind']}:${row['item_id']}'] = row;
    }
    for (final row in edits) {
      final slot = '${row['kind']}:${row['item_id']}';
      for (final back in await api.pushEdit(row, '${seen[slot]}')) {
        saved[slot] = back;
      }
    }
    for (final row in [...fresh, ...edits]) {
      final slot = '${row['kind']}:${row['item_id']}';
      if (saved.containsKey(slot)) {
        hashes[slot] = digests[slot];
        seen[slot] = '${saved[slot]!['updated_at'] ?? ''}';
        pushed++;
      } else {
        seen.remove(slot);
        clash = true;
      }
    }
    for (final id in (await Store.deletedChats()).keys) {
      // Skip a chat that is back on this phone, and one this server has no copy of.
      if (present.contains(id) || (hashes['chat:$id'] ?? nothing) == nothing) continue;
      for (final row in await api.pushDeleted('${state['user_id']}', 'chat', id)) {
        seen['chat:$id'] = '${row['updated_at'] ?? ''}';
      }
      hashes['chat:$id'] = nothing;
      pushed++;
    }
    state['hashes'] = hashes;
    state['seen'] = seen;
    state['last_sync_at'] = _now();
    await _save();
    return (pulled, pushed, clash);
  }

  /// Is this server copy the chat that was deleted, and not one somebody continued on another device since?
  static bool _staysDeleted(Map<String, dynamic> note, Map<String, dynamic> chat, String digest, Object? synced,
      String updatedAt) {
    if (digest == note['digest'] || digest == synced) return true;
    final at = '${note['at'] ?? ''}', saved = '${note['saved'] ?? ''}';
    if (at.isNotEmpty && updatedAt.isNotEmpty && updatedAt.compareTo(at) <= 0) return true;
    return saved.isNotEmpty && '${chat['saved'] ?? ''}'.compareTo(saved) <= 0;
  }
}
