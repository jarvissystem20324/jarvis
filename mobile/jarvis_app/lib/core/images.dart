// Making pictures, the same engines as the desktop's Image Gen page
// (jarvis/images.py), most reliable free one first:
//   1. Cloudflare Workers AI, FLUX.1 schnell — about 3 s, with a Cloudflare token
//   2. NVIDIA FLUX.1-dev — with the NVIDIA key that also drives Max mode
//   3. Pollinations — works with no key at all (one picture every ~45 s without one)
// Pictures are saved in the app's own folder; Share sends one anywhere.

import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';

import 'safety.dart';

const imageSizes = {
  'Square': (1024, 1024),
  'Portrait': (1024, 1536),
  'Landscape': (1536, 1024),
};

const _cloudflareModel = '@cf/black-forest-labs/flux-1-schnell';
const _fluxUrl = 'https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux.1-dev';
const _pollinationsUrl = 'https://image.pollinations.ai/prompt/';
const _pollinationsKeyedUrl = 'https://gen.pollinations.ai/image/';
const maxPromptChars = 4000;

class ImageError implements Exception {
  ImageError(this.message);
  final String message;
  @override
  String toString() => message;
}

class MadeImage {
  MadeImage(this.file, this.engine);
  final File file;
  final String engine;
}

class ImageMaker {
  ImageMaker({http.Client? client, Directory? folder})
      : _client = client ?? http.Client(),
        _folder = folder;

  final http.Client _client;
  final Directory? _folder;

  static Future<Directory> folder() async {
    final dir = Directory('${(await getApplicationDocumentsDirectory()).path}/images');
    if (!await dir.exists()) await dir.create(recursive: true);
    return dir;
  }

  /// Every picture made on this phone, newest first.
  static Future<List<File>> gallery({Directory? dir}) async {
    final folder = dir ?? await ImageMaker.folder();
    if (!await folder.exists()) return [];
    final files = <File>[
      await for (final f in folder.list())
        if (f is File && RegExp(r'\.(png|jpe?g|webp)$', caseSensitive: false).hasMatch(f.path)) f
    ];
    files.sort((a, b) => b.path.compareTo(a.path));        // names start with the time
    return files;
  }

  Future<MadeImage> make(String prompt, Map<String, String> keys, {String size = 'Square', int? seed}) async {
    prompt = prompt.trim();
    if (prompt.isEmpty) throw ImageError('Describe the picture first.');
    final refused = imageRefusalFor(prompt);
    if (refused != null) throw ImageError(refused);
    prompt = modest(prompt);
    if (prompt.length > maxPromptChars) prompt = prompt.substring(0, maxPromptChars);
    final (width, height) = imageSizes[size] ?? (1024, 1024);
    final s = seed ?? Random().nextInt(2000000000) + 1;

    final problems = <String>[];
    final cfToken = keys['CLOUDFLARE_API_TOKEN'] ?? '';
    final cfAccount = keys['CLOUDFLARE_ACCOUNT_ID'] ?? '';
    final nvidia = keys['NVIDIA_API_KEY'] ?? '';
    final attempts = <(String, bool, Future<Uint8List> Function())>[
      ('Cloudflare FLUX', cfToken.isNotEmpty && cfAccount.isNotEmpty,
          () => _cloudflare(prompt, s, cfToken, cfAccount)),
      ('NVIDIA FLUX', nvidia.isNotEmpty, () => _nvidia(prompt, width, height, nvidia)),
      ('Pollinations', true, () => _pollinations(prompt, width, height, s, keys['POLLINATIONS_API_KEY'] ?? '')),
    ];
    for (final (name, ready, run) in attempts) {
      if (!ready) continue;
      try {
        final bytes = await run();
        return MadeImage(await _save(prompt, bytes), name);
      } on ImageError catch (e) {
        problems.add('$name: ${e.message}');
      } catch (e) {
        problems.add('$name: unreachable');
      }
    }
    throw ImageError('No image service could make it right now.\n${problems.map((p) => '• $p').join('\n')}\n\n'
        'The reliable free fix: a Cloudflare token and account ID, or a free Pollinations key '
        '(enter.pollinations.ai), in Settings.');
  }

  Future<Uint8List> _cloudflare(String prompt, int seed, String token, String account) async {
    final reply = await _client
        .post(Uri.parse('https://api.cloudflare.com/client/v4/accounts/$account/ai/run/$_cloudflareModel'),
            headers: {'Authorization': 'Bearer $token', 'Content-Type': 'application/json'},
            body: jsonEncode({'prompt': prompt.length > 2048 ? prompt.substring(0, 2048) : prompt,
                              'steps': 4, 'seed': seed % 2147483647}))
        .timeout(const Duration(seconds: 60));
    if (reply.statusCode == 429) throw ImageError("today's free allowance is used up (it resets daily)");
    if (reply.statusCode >= 400) throw ImageError('HTTP ${reply.statusCode}');
    final encoded = (jsonDecode(reply.body)['result'] ?? {})['image'];
    if (encoded is! String || encoded.isEmpty) throw ImageError('no image in the reply');
    return base64Decode(encoded);
  }

  Future<Uint8List> _nvidia(String prompt, int width, int height, String key) async {
    // FLUX.1-dev takes only 768–1344 in steps of 64, and rejects a "seed".
    int fit(int v) => min(1344, max(768, v - v % 64));
    final reply = await _client
        .post(Uri.parse(_fluxUrl),
            headers: {'Authorization': 'Bearer $key', 'Content-Type': 'application/json', 'Accept': 'application/json'},
            body: jsonEncode({'prompt': prompt, 'mode': 'base', 'cfg_scale': 3.5,
                              'width': fit(width), 'height': fit(height), 'steps': 30}))
        .timeout(const Duration(seconds: 150));
    if (reply.statusCode >= 400) throw ImageError('HTTP ${reply.statusCode}');
    final body = jsonDecode(reply.body);
    var encoded = body['image'];
    if (encoded is! String || encoded.isEmpty) {
      final artifacts = body['artifacts'];
      encoded = (artifacts is List && artifacts.isNotEmpty) ? artifacts[0]['base64'] : null;
    }
    if (encoded is! String || encoded.isEmpty) throw ImageError('no image in the reply');
    return base64Decode(encoded);
  }

  Future<Uint8List> _pollinations(String prompt, int width, int height, int seed, String key) async {
    final query = 'width=$width&height=$height&model=flux&nologo=true&safe=true&referrer=jarvis-android&seed=$seed';
    final encoded = Uri.encodeComponent(prompt);
    final url = key.isNotEmpty ? '$_pollinationsKeyedUrl$encoded?$query' : '$_pollinationsUrl$encoded?$query';
    final headers = key.isNotEmpty ? {'Authorization': 'Bearer $key'} : <String, String>{};
    for (var attempt = 0; attempt < 2; attempt++) {
      final reply = await _client.get(Uri.parse(url), headers: headers).timeout(const Duration(seconds: 180));
      if (reply.statusCode >= 500 && attempt == 0) {
        await Future.delayed(const Duration(seconds: 3));     // 503 under load often clears in a moment
        continue;
      }
      if (reply.statusCode == 402 || reply.statusCode == 429) {
        throw ImageError(key.isEmpty ? 'the free tier without a key allows one picture every 45 seconds'
                                     : "this key's limit is reached for now");
      }
      if (reply.statusCode == 401) throw ImageError('the Pollinations key was refused');
      if (reply.statusCode >= 400) throw ImageError('HTTP ${reply.statusCode}, busy or down');
      if (!(reply.headers['content-type'] ?? '').startsWith('image/') || reply.bodyBytes.length < 1000) {
        throw ImageError('the answer was not a picture');
      }
      return reply.bodyBytes;
    }
    throw ImageError('busy or down');
  }

  Future<File> _save(String prompt, Uint8List bytes) async {
    final dir = _folder ?? await folder();
    if (!await dir.exists()) await dir.create(recursive: true);
    final isPng = bytes.length > 4 && bytes[0] == 0x89 && bytes[1] == 0x50;
    final stamp = DateTime.now().toIso8601String().replaceAll(RegExp(r'[^0-9]'), '').substring(0, 14);
    final words = prompt.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]+'), '-').replaceAll(RegExp(r'^-+|-+$'), '');
    final name = '$stamp-${words.length > 40 ? words.substring(0, 40) : words}';
    var file = File('${dir.path}/$name.${isPng ? 'png' : 'jpg'}');
    for (var n = 2; await file.exists(); n++) {
      file = File('${dir.path}/$name-$n.${isPng ? 'png' : 'jpg'}');
    }
    await file.writeAsBytes(bytes);
    return file;
  }
}
