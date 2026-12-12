// 15.0.2: pictures and updates on the phone. No real network: every server here is fake.

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:jarvis_app/core/images.dart';
import 'package:jarvis_app/core/safety.dart';
import 'package:jarvis_app/core/updates.dart';

final png = Uint8List.fromList([0x89, 0x50, 0x4E, 0x47, ...List.filled(2000, 7)]);

void main() {
  group('picture rules (same as the desktop)', () {
    test('suggestive pictures are refused, in English, Turkish and disguised', () {
      for (final p in ['a woman in a bikini', 'nude statue', 'ÇIPLAK kadın', 's3xy model', 'Lingerie ad']) {
        expect(imageRefusalFor(p), imageRefusal, reason: p);
      }
    });

    test('ordinary pictures are fine, including words that only look close', () {
      for (final p in ['a cat astronaut on the Moon', 'brass instruments', 'Antalya beach at sunset',
                       'sıkıcı bir pazartesi', 'a bravo sign']) {
        expect(imageRefusalFor(p), isNull, reason: p);
      }
    });

    test('pictures of people are steered to modest clothing, once', () {
      expect(modest('two people hiking'), 'two people hiking, $modestSuffix');
      expect(modest('a mountain lake'), 'a mountain lake');
      expect(modest(modest('a girl reading')), 'a girl reading, $modestSuffix');
    });
  });

  group('updates', () {
    test('versions compare as numbers', () {
      expect(isNewer('v15.0.10', '15.0.9'), isTrue);
      expect(isNewer('v15.0.1', '15.0.1'), isFalse);
      expect(isNewer('v15.0.1', '15.0.2'), isFalse);
      expect(isNewer('16.0', '15.9.9'), isTrue);
    });

    Map<String, dynamic> release(String tag, {bool apk = true, String host = 'https://github.com/'}) => {
          'tag_name': tag, 'name': 'JARVIS $tag Lite', 'body': 'JARVIS $tag Lite — title\n\n**Fixed** things.',
          'assets': [
            {'name': 'JARVIS.exe', 'browser_download_url': '${host}x/JARVIS.exe', 'size': 1},
            if (apk) {'name': apkName, 'browser_download_url': '${host}x/$apkName', 'size': 50526120},
          ],
        };

    test('a newer release with the Android app is offered, with plain notes', () {
      final u = updateFrom(release('v15.0.3'), '15.0.2')!;
      expect(u.version, '15.0.3');
      expect(u.apkUrl, 'https://github.com/x/$apkName');
      expect(u.notes, 'Fixed things.');
      expect(u.size, 50526120);
    });

    test('nothing is offered when it is not newer, has no APK, or is not from GitHub', () {
      expect(updateFrom(release('v15.0.2'), '15.0.2'), isNull);
      expect(updateFrom(release('v15.0.3', apk: false), '15.0.2'), isNull);
      expect(updateFrom(release('v15.0.3', host: 'https://evil.example/'), '15.0.2'), isNull);
    });
  });

  group('image engines', () {
    late Directory dir;
    setUp(() => dir = Directory.systemTemp.createTempSync('jarvis-images'));
    tearDown(() => dir.deleteSync(recursive: true));

    test('with no keys, Pollinations makes it and the file is saved', () async {
      final seen = <Uri>[];
      final maker = ImageMaker(folder: dir, client: MockClient((r) async {
        seen.add(r.url);
        return http.Response.bytes(png, 200, headers: {'content-type': 'image/png'});
      }));
      final made = await maker.make('a red fox in snow', {}, size: 'Portrait', seed: 7);
      expect(made.engine, 'Pollinations');
      expect(seen.single.host, 'image.pollinations.ai');
      expect(seen.single.queryParameters['width'], '1024');
      expect(seen.single.queryParameters['height'], '1536');
      expect(seen.single.queryParameters['safe'], 'true');
      expect(made.file.existsSync() && made.file.path.endsWith('.png'), isTrue);
      expect((await ImageMaker.gallery(dir: dir)).length, 1);
    });

    test('Cloudflare goes first when its token and account ID are there', () async {
      final maker = ImageMaker(folder: dir, client: MockClient((r) async {
        expect(r.url.host, 'api.cloudflare.com');
        expect(r.url.path, contains('/accounts/acct-1/ai/run/'));
        expect(r.headers['Authorization'], 'Bearer cf-token');
        return http.Response(jsonEncode({'result': {'image': base64Encode(png)}}), 200);
      }));
      final made = await maker.make('a lighthouse', {'CLOUDFLARE_API_TOKEN': 'cf-token', 'CLOUDFLARE_ACCOUNT_ID': 'acct-1'});
      expect(made.engine, 'Cloudflare FLUX');
    });

    test('when NVIDIA fails, it falls through to Pollinations', () async {
      final maker = ImageMaker(folder: dir, client: MockClient((r) async {
        if (r.url.host == 'ai.api.nvidia.com') return http.Response('{}', 422);
        return http.Response.bytes(png, 200, headers: {'content-type': 'image/png'});
      }));
      final made = await maker.make('a lighthouse', {'NVIDIA_API_KEY': 'nv'});
      expect(made.engine, 'Pollinations');
    });

    test('a refused prompt never reaches any service', () async {
      var calls = 0;
      final maker = ImageMaker(folder: dir, client: MockClient((r) async {
        calls++;
        return http.Response('', 500);
      }));
      await expectLater(maker.make('a woman in lingerie', {}), throwsA(isA<ImageError>()));
      expect(calls, 0);
    });

    test('when every engine fails, the error says why and how to fix it', () async {
      final maker = ImageMaker(folder: dir, client: MockClient((r) async => http.Response('', 429)));
      try {
        await maker.make('a lighthouse', {});
        fail('should have thrown');
      } on ImageError catch (e) {
        expect(e.message, contains('one picture every 45 seconds'));
        expect(e.message, contains('Settings'));
      }
    });
  });
}
