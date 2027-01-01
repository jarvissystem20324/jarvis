// 17.0: say a job instead of typing it, and send photos with it. The server is a map; the encryption is real.

import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis_app/core/account.dart';
import 'package:jarvis_app/core/crypto.dart';
import 'package:jarvis_app/core/pclink.dart';
import 'package:jarvis_app/core/speech.dart';
import 'package:jarvis_app/core/supabase.dart';
import 'package:jarvis_app/ui/pc_screen.dart';

import 'pclink_test.dart' show FakeServer, account, fromPc, key;

class Server extends FakeServer {
  Server(super.name);
  final order = <String>[];
  String breaksAt = '';

  @override
  Future<void> linkPush(Map<String, dynamic> row) async {
    if ('${row['part']}' == breaksAt) throw AccountError('No room (400)');
    await super.linkPush(row);
    order.add('${row['part']}');
  }
}

class FakeSpeech implements Speech {
  String says = '';
  SpeechProblem? problem;
  Completer<String>? waiting;
  bool? turkish;

  @override
  Future<String> listen({required bool turkish, required void Function(String) heard}) async {
    this.turkish = turkish;
    if (problem != null) throw problem!;
    heard(says);
    return (waiting = Completer<String>()).future;
  }

  @override
  Future<void> stop() async => waiting?.complete(says);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Server tokyo, ohio;
  late PcLink link;
  late Directory dir;
  setUp(() {
    FlutterSecureStorage.setMockInitialValues({});
    Account.newQueue();
    (tokyo, ohio) = (Server('tokyo'), Server('ohio'));
    link = PcLink(account(tokyo, ohio));
    dir = Directory.systemTemp.createTempSync('photos');
  });
  tearDown(() => dir.deleteSync(recursive: true));

  File photo(int size, [String name = 'a.jpg']) =>
      File('${dir.path}/$name')..writeAsBytesSync(Uint8List.fromList(List.generate(size, (i) => i % 251)));
  Future<void> pc({bool photos = true}) async {
    await fromPc(tokyo, 'pc', 'here', {'v': 1, 'name': 'DESK', if (photos) 'can': ['photo']});
    tokyo.order.clear();
  }

  test('a photo goes up in pieces, encrypted, before the job', () async {
    await pc();
    final file = photo(1500000), job = await link.send('make a table', photos: [file]);
    expect(tokyo.order, ['file-90-0', 'file-90-1', 'job']);
    final bytes = <int>[];
    for (final part in ['file-90-0', 'file-90-1']) {
      final row = tokyo.rows['${job.id}/$part']!;
      bytes.addAll(base64Decode((await openItem(key, 'pc-$part', job.id, row['ciphertext'], row['nonce']) as Map)['data']));
    }
    expect(bytes, file.readAsBytesSync());
    final row = tokyo.rows['${job.id}/job']!;
    final payload = await openItem(key, 'pc-job', job.id, row['ciphertext'], row['nonce']) as Map;
    expect(payload['photos'], [{'index': 90, 'parts': 2, 'size': 1500000}]);
  });

  test('a PC that is not updated gets no photo, but still gets a job without one', () async {
    await pc(photos: false);
    await expectLater(link.send('x', photos: [photo(10)]), throwsA(predicate((e) => '$e'.contains('Update JARVIS on your PC'))));
    expect(tokyo.order, isEmpty);
    await link.send('x');
    expect(tokyo.order, ['job']);
  });

  test('a PC that is off is called off, not old', () async {
    await expectLater(link.send('x', photos: [photo(10)]), throwsA(predicate((e) => '$e'.contains("isn't connected"))));
    expect(tokyo.order, isEmpty);
  });

  test('if a piece fails, nothing is left on the server and no job is sent', () async {
    await pc();
    tokyo.breaksAt = 'file-91-0';
    await expectLater(link.send('x', photos: [photo(10), photo(10, 'b.jpg')]), throwsA(isA<AccountError>()));
    expect(tokyo.rows.keys, ['pc/here']);
  });

  test('a photo that is too big is refused here, in words', () async {
    await pc();
    await expectLater(link.send('x', photos: [photo(6000001)]), throwsA(predicate((e) => '$e'.contains('too big'))));
    expect(tokyo.order, isEmpty);
  });

  test('what the phone says went wrong becomes a sentence', () {
    expect(speechWords('error_permission'), contains('microphone'));
    expect(speechWords('error_no_match'), contains("didn't hear"));
    expect(speechWords('error_speech_timeout'), contains("didn't hear"));
    expect(speechWords('error_network'), contains('internet'));
    expect(speechWords('error_language_unavailable'), contains('language'));
    expect(speechWords('something new'), isNot(contains('something new')));
  });

  Future<void> until(WidgetTester t, bool Function() done) async {
    for (var i = 0; i < 100 && !done(); i++) {
      await t.runAsync(() => Future.delayed(const Duration(milliseconds: 40)));
      await t.pump(const Duration(milliseconds: 40));
    }
    expect(done(), isTrue);
  }

  /// Close the screen and let a request that is under way finish: all requests wait in one queue.
  Future<void> leave(WidgetTester t) async {
    await t.pumpWidget(const SizedBox());
    for (var i = 0; i < 12; i++) {
      await t.runAsync(() => Future.delayed(const Duration(milliseconds: 30)));
      await t.pump();
    }
  }

  Future<void> open(WidgetTester t, {FakeSpeech? speech, Future<File?> Function(bool)? pick, bool photos = true}) async {
    t.view.physicalSize = const Size(360 * 3, 900 * 3);
    t.view.devicePixelRatio = 3;
    addTearDown(t.view.reset);
    await t.runAsync(() => pc(photos: photos));
    await t.pumpWidget(MaterialApp(home: PcScreen(link: link, speech: speech ?? FakeSpeech(), pickPhoto: pick)));
    await until(t, () => find.text('DESK is ready').evaluate().isNotEmpty);
  }

  testWidgets('what was said lands in the box, after what was there, and is not sent by itself', (t) async {
    final speech = FakeSpeech()..says = 'slayt hazırla';
    await open(t, speech: speech);
    await t.enterText(find.byKey(const Key('pc-goal')), 'Lütfen');
    await t.tap(find.text('EN'));
    await t.pump();
    await t.tap(find.text('TR'));
    await t.pump();
    await t.tap(find.byTooltip('Say it'));
    await t.pump();
    expect(speech.turkish, isTrue);
    expect(find.text('Lütfen slayt hazırla'), findsOneWidget);
    await t.tap(find.byTooltip('Stop listening'));
    await t.pump();
    expect(find.text('Lütfen slayt hazırla'), findsOneWidget);
    expect(find.byTooltip('Say it'), findsOneWidget);
    expect(tokyo.order, isEmpty);
    await leave(t);
  });

  testWidgets('not allowed: a sentence, no job', (t) async {
    await open(t, speech: FakeSpeech()..problem = SpeechProblem(speechWords('error_permission')));
    await t.tap(find.byTooltip('Say it'));
    await t.pump();
    expect(find.textContaining('microphone'), findsOneWidget);
    expect(find.byTooltip('Say it'), findsOneWidget);
    expect(tokyo.order, isEmpty);
    await leave(t);
  });

  testWidgets('at most three photos, each can be taken off again, and they can go without words', (t) async {
    await open(t, pick: (camera) async => photo(20, '${DateTime.now().microsecondsSinceEpoch}.jpg'));
    for (var i = 0; i < 3; i++) {
      await t.tap(find.byTooltip('Add a photo'));
      await t.pumpAndSettle();
      await t.tap(find.text('Take a photo'));
      await t.pumpAndSettle();
    }
    expect(find.byTooltip('Remove photo'), findsNWidgets(3));
    expect(find.byTooltip('Add a photo'), findsNothing);
    await t.tap(find.byTooltip('Remove photo').first);
    await t.pumpAndSettle();
    expect(find.byTooltip('Remove photo'), findsNWidgets(2));
    await t.tap(find.byKey(const Key('pc-send')));
    await until(t, () => tokyo.order.contains('job') && find.byTooltip('Remove photo').evaluate().isEmpty);
    expect(tokyo.order, ['file-90-0', 'file-91-0', 'job']);
    expect(find.byTooltip('Remove photo'), findsNothing);
    expect(t.takeException(), isNull);
    await leave(t);
  });

  testWidgets('cancelling the camera changes nothing; an old PC is explained before a photo is taken', (t) async {
    var opened = 0;
    await open(t, photos: false, pick: (camera) async {
      opened++;
      return null;
    });
    await t.tap(find.byTooltip('Add a photo'));
    await t.pumpAndSettle();
    expect(find.textContaining('Update JARVIS on your PC'), findsOneWidget);
    expect(opened, 0);
    await leave(t);
  });
}
