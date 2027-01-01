// 16.0.4: a chat continued on one device reaches the other — the same rules as tests/test_chat_sync.py on Windows.

import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis_app/core/account.dart';
import 'package:jarvis_app/core/join.dart';
import 'package:jarvis_app/core/store.dart';

import 'chat_delete_test.dart' show Rows;
import 'failover_test.dart' show email, password, setUpServers;

List<Message> turn(String q, [String? a]) =>
    [{'role': 'user', 'content': q}, {'role': 'assistant', 'content': a ?? 're: $q'}];
List<Message> say(List<String> qs) => [for (final q in qs) ...turn(q)];

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory root;
  var folder = '';

  setUp(() {
    root = Directory.systemTemp.createTempSync('jarvis-sync');
    FlutterSecureStorage.setMockInitialValues({});
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
        const MethodChannel('plugins.flutter.io/path_provider'), (_) async => folder);
  });
  tearDown(() => root.deleteSync(recursive: true));

  void on(String name) => folder = (Directory('${root.path}/$name')..createSync()).path;

  Future<(Future<void> Function(String), Rows, Rows)> two() async {
    final (t, _) = await setUpServers();
    final tokyo = Rows('tokyo')..rule = true, ohio = Rows('ohio')..rule = true;
    tokyo.peer = ohio;
    ohio.peer = tokyo;
    tokyo.users.addAll(t.users);
    tokyo.profiles.addAll(t.profiles);
    final accounts = <String, Account>{};
    for (final name in ['a', 'b']) {
      on(name);
      accounts[name] = Account({'tokyo': tokyo, 'ohio': ohio}, {});
      await accounts[name]!.signIn(email, password);
    }
    return ((String name) async {
      on(name);
      await accounts[name]!.sync();
    }, tokyo, ohio);
  }

  Future<void> write(String device, List<Message> messages, {String saved = '2027-01-01T10:00:00', String summary = ''}) {
    on(device);
    return Store.writeChat('trip', {'name': 'Trip', 'saved': saved, 'mode': 'mid', 'code_mode': false,
      'summary': summary, 'instructions': '', 'messages': messages});
  }

  Future<Object?> read(String device) async {
    on(device);
    return (await Store.readChat('trip'))?['messages'];
  }

  test('new messages reach the other device and come back', () async {
    final (sync, _, _) = await two();
    await write('a', say(['one']));
    for (final d in ['a', 'b']) {
      await sync(d);
    }
    await write('b', say(['one', 'two']));
    for (final d in ['b', 'a']) {
      await sync(d);
    }
    expect(await read('a'), say(['one', 'two']));
  });

  test('continued on both: everything is kept, on both, and then it is quiet', () async {
    final (sync, tokyo, ohio) = await two();
    await write('a', say(['one']));
    for (final d in ['a', 'b']) {
      await sync(d);
    }
    await write('a', say(['one', 'from a']));
    await write('b', say(['one', 'from b']), saved: '2027-01-01T11:00:00');
    for (final d in ['a', 'b', 'a', 'b']) {
      await sync(d);
    }
    expect(await read('a'), say(['one', 'from a', 'from b']));
    expect(await read('b'), await read('a'));
    final before = (tokyo.clock, ohio.clock);
    for (final d in ['a', 'b']) {
      await sync(d);
    }
    expect((tokyo.clock, ohio.clock), before);
  });

  test('a retried answer replaces the old one; a shortened long chat stays whole', () async {
    final (sync, _, _) = await two();
    await write('a', [...say(['one']), ...turn('two', 'bad')]);
    for (final d in ['a', 'b']) {
      await sync(d);
    }
    await write('a', [...say(['one']), ...turn('two', 'good')]);
    for (final d in ['a', 'b', 'a']) {
      await sync(d);
    }
    expect(await read('b'), [...say(['one']), ...turn('two', 'good')]);
    await write('a', [...turn('two', 'good'), ...turn('three')], summary: 'one');
    for (final d in ['a', 'b', 'a', 'b']) {
      await sync(d);
    }
    expect(await read('b'), [...say(['one']), ...turn('two', 'good'), ...turn('three')]);
  });

  test('another device is faster between reading and writing', () async {
    final (sync, tokyo, _) = await two();
    await write('a', say(['one']));
    for (final d in ['a', 'b']) {
      await sync(d);
    }
    await write('a', say(['one', 'from a']));
    await write('b', say(['one', 'from b']));
    await sync('b');
    // "a" believes it has seen the newest version: the server must refuse, not overwrite.
    expect(await tokyo.pushEdit({'kind': 'chat', 'item_id': 'trip'}, 'an older time'), isEmpty);
    for (final d in ['a', 'b', 'a']) {
      await sync(d);
    }
    expect(await read('a'), say(['one', 'from b', 'from a']));
    expect(await read('b'), await read('a'));
  });

  test('joining keeps every turn once, and joining again changes nothing', () {
    final a = say(['1', '2', 'x', '3', '4']), b = say(['1', '2', '3', 'y']);
    final both = join(a, b);
    expect(both, say(['1', '2', 'x', '3', 'y', '4']));
    expect(join(a, both), both);
    expect(join(both, b), both);
    expect(join([], b), b);
    expect(join(a, null), a);
  });
}
