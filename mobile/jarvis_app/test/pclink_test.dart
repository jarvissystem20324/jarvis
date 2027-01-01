// 15.4.21q2: jobs for the PC, with a server that is a map. The encryption is real.

import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis_app/core/account.dart';
import 'package:jarvis_app/core/crypto.dart';
import 'package:jarvis_app/core/pclink.dart';
import 'package:jarvis_app/core/supabase.dart';
import 'package:jarvis_app/ui/pc_screen.dart';

class FakeServer extends Supabase {
  FakeServer(String name) : super(servers.firstWhere((s) => s.name == name));
  final rows = <String, Map<String, dynamic>>{};
  bool down = false;

  @override
  Future<void> linkPush(Map<String, dynamic> row) async {
    if (down) throw ServerDown('down (503)');
    rows['${row['job_id']}/${row['part']}'] = {...row, 'age_seconds': 0};
  }

  @override
  Future<List<Map<String, dynamic>>> linkPull(List<String> parts, {String job = ''}) async {
    if (down) throw ServerDown('down (503)');
    return [for (final r in rows.values.toList().reversed)
      if (parts.contains(r['part']) && (job.isEmpty || r['job_id'] == job)) r];
  }

  @override
  Future<void> linkDelete(String job) async => rows.removeWhere((k, _) => k.startsWith('$job/'));
}

final key = randomBytes(32);
const later = 99999999999;

Account account(FakeServer tokyo, FakeServer ohio) => Account({'tokyo': tokyo, 'ohio': ohio}, {
      'user_id': 'u-tokyo', 'data_key': b64(key), 'email': 'ada@example.com', 'server': 'tokyo',
      'access_token': 't', 'refresh_token': 'r', 'expires_at': later,
      'mirror': {'server': 'ohio', 'user_id': 'u-ohio', 'access_token': 'o', 'refresh_token': 'r', 'expires_at': later},
    });

/// What the PC would write.
Future<void> fromPc(FakeServer server, String job, String part, Object payload) async {
  final (c, n) = await sealItem(key, 'pc-$part', job, payload);
  await server.linkPush({'job_id': job, 'part': part, 'ciphertext': c, 'nonce': n});
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late FakeServer tokyo, ohio;
  late PcLink link;
  setUp(() {
    FlutterSecureStorage.setMockInitialValues({});
    (tokyo, ohio) = (FakeServer('tokyo'), FakeServer('ohio'));
    link = PcLink(account(tokyo, ohio));
  });

  test('a job is sent encrypted, with an id nobody can guess', () async {
    final a = await link.send('my secret plan'), b = await link.send('my secret plan');
    expect(a.id, matches(r'^[A-Za-z0-9_-]{8,64}$'));
    expect(a.id, isNot(b.id));
    final row = tokyo.rows['${a.id}/job']!;
    expect(jsonEncode(row), isNot(contains('secret')));
    final payload = await openItem(key, 'pc-job', a.id, row['ciphertext'], row['nonce']) as Map;
    expect(payload['goal'], 'my secret plan');
    expect(payload['kind'], 'auto');
  });

  test('the PC is found on either server, and an old sign of life counts as off', () async {
    expect(await link.findPc(), isNull);
    expect(link.account.serverName, 'tokyo');
    await fromPc(ohio, 'pc', 'here', {'name': 'DESK'});
    expect((await link.findPc())?.name, 'DESK');
    expect(link.account.serverName, 'ohio');
    ohio.rows['pc/here']!['age_seconds'] = pcGoneSeconds + 1;
    expect(await link.findPc(), isNull);
  });

  test('a job is followed, answered and its file put together', () async {
    final job = await link.send('make slides');
    expect(await link.check(job.id), isNull);
    await fromPc(tokyo, job.id, 'state', {
      'goal': 'make slides', 'status': 'running', 'progress': 0.5, 'steps': [['Write', 'running', 'page 2']],
      'ask': {'id': 'q1', 'title': 'Read a file', 'detail': 'cv.pdf', 'why': 'w'},
    });
    final now = (await link.check(job.id))!;
    expect(now.finished, isFalse);
    await link.answer(now, now.ask!, false);
    final row = tokyo.rows['${job.id}/answer']!;
    expect(await openItem(key, 'pc-answer', job.id, row['ciphertext'], row['nonce']), {'ask': 'q1', 'allow': false});

    await fromPc(tokyo, job.id, 'file-0-0', {'data': base64Encode([1, 2, 3])});
    await fromPc(tokyo, job.id, 'file-0-1', {'data': base64Encode([4])});
    await fromPc(tokyo, job.id, 'state', {'goal': 'make slides', 'status': 'done',
        'files': [{'name': '../../evil.pptx', 'size': 4, 'parts': 2}]});
    final done = (await link.jobs()).single;
    expect(done.finished, isTrue);
    final dir = await Directory.systemTemp.createTemp('pc');
    final file = await link.download(done, done.files.single, into: dir);
    expect(await file.readAsBytes(), [1, 2, 3, 4]);
    expect(file.parent.path.replaceAll('\\', '/'), endsWith('/from-pc/${job.id}'));
    await dir.delete(recursive: true);
  });

  test('a row written with another key is ignored', () async {
    final (c, n) = await sealItem(randomBytes(32), 'pc-state', 'j1234567', {'status': 'done', 'result': 'fake'});
    await tokyo.linkPush({'job_id': 'j1234567', 'part': 'state', 'ciphertext': c, 'nonce': n});
    expect(await link.jobs(), isEmpty);
  });

  test('one server down: the job goes to the other', () async {
    tokyo.down = true;
    final job = await link.send('hello');
    expect(ohio.rows.containsKey('${job.id}/job'), isTrue);
  });

  testWidgets('the screen says how to connect, then sends, asks and shows the result', (tester) async {
    tester.view.physicalSize = const Size(360 * 3, 740 * 3);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    Future<void> tick([int ms = 2600]) async {
      await tester.pump(Duration(milliseconds: ms));
      await tester.runAsync(() => Future.delayed(const Duration(milliseconds: 120)));
      await tester.pump();
    }

    await tester.pumpWidget(MaterialApp(home: PcScreen(goal: 'make slides', link: link)));
    await tick(10);
    expect(find.textContaining("isn't connected"), findsOneWidget);
    expect(tester.widget<FilledButton>(find.byKey(const Key('pc-send'))).onPressed, isNull);

    await tester.runAsync(() => fromPc(tokyo, 'pc', 'here', {'name': 'DESK'}));
    for (var i = 0; i < 7; i++) {
      await tick();
    }
    expect(find.text('DESK is ready'), findsOneWidget);
    await tester.tap(find.byKey(const Key('pc-send')));
    await tick(10);
    final id = tokyo.rows.values.firstWhere((r) => r['part'] == 'job')['job_id'] as String;
    expect(find.text('Sent, waiting for your PC'), findsOneWidget);

    await tester.runAsync(() => fromPc(tokyo, id, 'state', {'goal': 'make slides', 'status': 'running',
        'ask': {'id': 'q1', 'title': 'Read a file', 'detail': 'cv.pdf', 'why': 'w'}}));
    await tick();
    expect(find.text('Read a file?'), findsOneWidget);
    await tester.ensureVisible(find.text('Allow'));
    await tester.tap(find.text('Allow'));
    await tick(10);
    expect(tokyo.rows.containsKey('$id/answer'), isTrue);
    expect(find.text('Answer sent…'), findsOneWidget);

    await tester.runAsync(() => fromPc(tokyo, id, 'state', {'goal': 'make slides', 'status': 'done',
        'result': 'Your slides are ready.', 'files': [{'name': 'slides.pptx', 'size': 2048, 'parts': 1}]}));
    await tick();
    expect(find.text('Your slides are ready.'), findsOneWidget);
    expect(find.textContaining('slides.pptx'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });
}
