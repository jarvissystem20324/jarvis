// 16.0.3: deleting a chat on the phone — the same rules as tests/test_chat_delete.py on Windows.
// The pretend servers behave like the real ones: changing a row does NOT move its updated_at.

import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis_app/core/account.dart';
import 'package:jarvis_app/core/store.dart';
import 'package:jarvis_app/ui/chat_screen.dart';

import 'failover_test.dart' show FakeServer, email, password, setUpServers;

class Rows extends FakeServer {
  Rows(super.name);
  final items = <String, Map<String, dynamic>>{};
  int clock = 0;

  @override
  Future<List<Map<String, dynamic>>> pull(String since) async => [
        for (final r in items.values) if ('${r['updated_at']}'.compareTo(since) > 0) Map.of(r)
      ]..sort((a, b) => '${a['updated_at']}'.compareTo('${b['updated_at']}'));

  bool rule = false; // the server rule from 16.0.4: a changed row gets a new updated_at

  @override
  Future<List<Map<String, dynamic>>> pushNew(List<Map<String, dynamic>> rows) =>
      push([for (final r in rows) if (!items.containsKey('${r['kind']}:${r['item_id']}')) r]);

  @override
  Future<List<Map<String, dynamic>>> pushEdit(Map<String, dynamic> row, String seen) async =>
      items['${row['kind']}:${row['item_id']}']?['updated_at'] == seen ? push([row]) : [];

  @override
  Future<List<Map<String, dynamic>>> push(List<Map<String, dynamic>> rows) async => [
        for (final r in rows)
          items['${r['kind']}:${r['item_id']}'] = {
            ...r,
            'updated_at': (rule ? null : items['${r['kind']}:${r['item_id']}']?['updated_at']) ??
                '2026-12-31T00:00:${(++clock).toString().padLeft(4, '0')}',
          }
      ];

  @override
  Future<List<Map<String, dynamic>>> pushDeleted(String userId, String kind, String itemId) {
    items.remove('$kind:$itemId');
    return push([{'user_id': userId, 'kind': kind, 'item_id': itemId, 'ciphertext': '', 'nonce': '', 'deleted': true}]);
  }

  bool gone(String id) => items['chat:$id']?['deleted'] == true && items['chat:$id']?['ciphertext'] == '';
}

Map<String, dynamic> chat(String name, String saved) =>
    {'name': name, 'saved': saved, 'messages': [{'role': 'user', 'content': 'hello'}]};

Future<List<String>> ids() async => [for (final c in await Store.chats()) '${c['_id']}']..sort();

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory folder;

  setUp(() {
    folder = Directory.systemTemp.createTempSync('jarvis-chats');
    FlutterSecureStorage.setMockInitialValues({});
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
        const MethodChannel('plugins.flutter.io/path_provider'), (_) async => folder.path);
  });
  tearDown(() => folder.deleteSync(recursive: true));

  Future<(Account, Rows, Rows)> signedIn() async {
    final (t, _) = await setUpServers();
    final tokyo = Rows('tokyo'), ohio = Rows('ohio');
    tokyo.peer = ohio;
    ohio.peer = tokyo;
    tokyo.users.addAll(t.users);
    tokyo.profiles.addAll(t.profiles);
    final account = Account({'tokyo': tokyo, 'ohio': ohio}, {});
    await account.signIn(email, password);
    return (account, tokyo, ohio);
  }

  test('a deleted chat goes from both servers and never comes back', () async {
    final (account, tokyo, ohio) = await signedIn();
    await Store.writeChat('trip', chat('Trip', '2026-12-31T10:00:00'));
    await Store.writeChat('homework', chat('Homework', '2026-12-31T10:00:00'));
    await account.sync();
    expect(tokyo.gone('trip') || ohio.gone('trip'), isFalse);
    await Store.deleteChat('trip');
    await account.sync();
    await account.sync();
    expect(tokyo.gone('trip') && ohio.gone('trip'), isTrue);
    expect(tokyo.gone('homework') || ohio.gone('homework'), isFalse);
    expect(await ids(), ['homework']);
  });

  test('deleted on the PC or the website: gone here and on the backup too', () async {
    final (account, tokyo, ohio) = await signedIn();
    await Store.writeChat('trip', chat('Trip', '2026-12-31T10:00:00'));
    await account.sync();
    await tokyo.pushDeleted('u', 'chat', 'trip');
    await account.sync();
    expect(await ids(), isEmpty);
    expect(ohio.gone('trip'), isTrue);
  });

  test('a chat continued here survives a deletion elsewhere', () async {
    final (account, tokyo, _) = await signedIn();
    await Store.writeChat('trip', chat('Trip', '2026-12-31T10:00:00'));
    await account.sync();
    await Store.writeChat('trip', chat('Trip, with more', '2026-12-31T11:00:00'));
    await tokyo.pushDeleted('u', 'chat', 'trip');
    await account.sync();
    expect(await ids(), ['trip']);
    expect(tokyo.gone('trip'), isFalse);
  });

  test('missing files never empty the account', () async {
    final (account, tokyo, _) = await signedIn();
    await Store.writeChat('trip', chat('Trip', '2026-12-31T10:00:00'));
    await account.sync();
    File('${folder.path}/chats/trip.json').deleteSync();
    await account.sync();
    expect(tokyo.gone('trip'), isFalse);
  });

  test('deleted while signed out stays deleted after signing in', () async {
    final (account, tokyo, ohio) = await signedIn();
    await Store.writeChat('trip', chat('Trip', '2026-12-31T10:00:00'));
    await account.sync();
    await Store.deleteChat('trip');
    final again = Account({'tokyo': tokyo, 'ohio': ohio}, {});
    await again.signIn(email, password);
    await again.sync();
    expect(await ids(), isEmpty);
    expect(tokyo.gone('trip') && ohio.gone('trip'), isTrue);
  });

  test('chats with Turkish letters in their name are kept', () async {
    await Store.writeChat('gezi-planı', chat('Gezi planı', '2026-12-31T10:00:00'));
    await Store.writeChat('../../secret', chat('no', '2026-12-31T10:00:00'));
    expect(await ids(), ['gezi-planı']);
  });

  testWidgets('the bin in the chat list asks first', (tester) async {
    await tester.runAsync(() => Store.writeChat('trip', chat('Trip', '2026-12-31T10:00:00')));
    await tester.pumpWidget(const MaterialApp(home: ChatScreen()));
    // Every real file step needs a turn of its own: wait for the result, not for a number of turns.
    Future<void> settle([bool Function()? done]) async {
      for (var i = 0; i < 80; i++) {
        await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 30)));
        await tester.pump(const Duration(milliseconds: 300));
        if (i > 4 && (done == null || done())) return;
      }
    }

    bool shown(String text) => find.text(text).evaluate().isNotEmpty;

    await settle();
    tester.state<ScaffoldState>(find.byType(Scaffold).first).openDrawer();
    await settle(() => shown('Trip'));
    expect(find.text('Trip'), findsOneWidget);
    await tester.tap(find.byTooltip('Delete chat'));
    await settle(() => shown('Cancel'));
    await tester.tap(find.text('Cancel'));
    await settle();
    expect(find.text('Trip'), findsOneWidget);
    await tester.tap(find.byTooltip('Delete chat'));
    await settle(() => shown('Cancel'));
    await tester.tap(find.text('Delete'));
    await settle(() => !shown('Trip'));
    expect(find.text('Trip'), findsNothing);
    expect(await tester.runAsync(ids), isEmpty);
  });
}
