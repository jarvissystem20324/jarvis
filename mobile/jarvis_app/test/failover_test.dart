// 15.1.1: two JARVIS account servers (Tokyo and Ohio) and switching between
// them on the phone — the same behaviour as tests/test_failover.py on Windows.

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis_app/core/account.dart';
import 'package:jarvis_app/core/crypto.dart';
import 'package:jarvis_app/core/supabase.dart';

const email = 'ada@example.com';
const password = 'Correct-Horse-9';

/// A server that can be taken down; accounts are {email: secret}.
class FakeServer extends Supabase {
  FakeServer(String name) : super(servers.firstWhere((s) => s.name == name));
  bool down = false;
  final users = <String, String>{};
  final profiles = <String, Map<String, dynamic>>{};
  FakeServer? peer;

  void _check() {
    if (down) throw ServerDown('${server.name} is down (503)');
  }

  Map<String, dynamic> _session(String email) =>
      {'access_token': 'tok-${server.name}-$email', 'refresh_token': 'r-$email', 'expires_in': 3600,
       'user': {'id': '${server.name}-$email'}};

  @override
  Future<Map<String, dynamic>> signIn(String email, String secret) async {
    _check();
    if (users[email] != secret) throw AccountError('Invalid login credentials (400)');
    return _session(email);
  }

  @override
  Future<Map<String, dynamic>?> getProfile(String userId) async {
    _check();
    return profiles[userId];
  }

  @override
  Future<void> mirror(String tokenElsewhere, String secret) async {
    _check();
    if (peer!.down) throw AccountError("The other JARVIS server didn't answer. (502)");
    final email = tokenElsewhere.split('-').skip(2).join('-');
    users[email] = secret;
    profiles['${server.name}-$email'] = Map.of(peer!.profiles['${peer!.server.name}-$email']!);
  }
}

Future<(FakeServer, FakeServer)> setUpServers({bool onTokyo = true, bool onOhio = false}) async {
  final tokyo = FakeServer('tokyo'), ohio = FakeServer('ohio');
  tokyo.peer = ohio;
  ohio.peer = tokyo;
  final keys = await derive(email, password);
  final profile = {'wrapped_key_password': await wrap(keys.enc, randomBytes(32), 'jarvis-data-key-v1')};
  for (final (server, has) in [(tokyo, onTokyo), (ohio, onOhio)]) {
    if (!has) continue;
    server.users[email] = keys.auth;
    server.profiles['${server.server.name}-$email'] = Map.of(profile);
  }
  return (tokyo, ohio);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  test('signing in keeps a copy of the account on the backup', () async {
    final (tokyo, ohio) = await setUpServers();
    final acct = Account({'tokyo': tokyo, 'ohio': ohio}, {});
    await acct.signIn(email, password);
    expect(acct.serverName, 'tokyo');
    expect(acct.backupReady, isTrue);
    expect(ohio.users.containsKey(email), isTrue);
  });

  test('when Tokyo is down, signing in uses Ohio', () async {
    final (tokyo, ohio) = await setUpServers(onOhio: true);
    tokyo.down = true;
    final acct = Account({'tokyo': tokyo, 'ohio': ohio}, {});
    await acct.signIn(email, password);
    expect(acct.serverName, 'ohio');
    expect(acct.signedIn, isTrue);
  });

  test('an account only on the backup still signs in', () async {
    final (tokyo, ohio) = await setUpServers(onTokyo: false, onOhio: true);
    final acct = Account({'tokyo': tokyo, 'ohio': ohio}, {});
    await acct.signIn(email, password);
    expect(acct.serverName, 'ohio');
  });

  test('a wrong password is still wrong', () async {
    final (tokyo, ohio) = await setUpServers(onOhio: true);
    final acct = Account({'tokyo': tokyo, 'ohio': ohio}, {});
    expect(() => acct.signIn(email, 'Not-The-Password-1'),
        throwsA(isA<AccountError>().having((e) => e.message, 'message', 'Wrong email or password.')));
  });

  test('both servers down says so', () async {
    final (tokyo, ohio) = await setUpServers(onOhio: true);
    tokyo.down = ohio.down = true;
    final acct = Account({'tokyo': tokyo, 'ohio': ohio}, {});
    expect(() => acct.signIn(email, password), throwsA(isA<ServerDown>()));
  });

  test('the backup failing never breaks signing in', () async {
    final (tokyo, ohio) = await setUpServers();
    ohio.down = true;
    final acct = Account({'tokyo': tokyo, 'ohio': ohio}, {});
    await acct.signIn(email, password);
    expect(acct.signedIn, isTrue);
    expect(acct.backupReady, isFalse);
  });

  test('switching swaps the two sessions and back', () async {
    final (tokyo, ohio) = await setUpServers();
    final acct = Account({'tokyo': tokyo, 'ohio': ohio}, {});
    await acct.signIn(email, password);
    expect(acct.switchServer(), isTrue);
    expect(acct.serverName, 'ohio');
    expect(acct.state['user_id'], 'ohio-$email');
    expect(acct.switchServer(), isTrue);
    expect(acct.serverName, 'tokyo');
    expect(acct.state['user_id'], 'tokyo-$email');
  });

  test('the two servers are public values only', () {
    for (final s in servers) {
      expect(s.url, startsWith('https://'));
      expect(s.key, startsWith('sb_publishable_'));
    }
  });
}
