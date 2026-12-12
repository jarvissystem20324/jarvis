// Updates: is there a newer JARVIS than this one? Asks GitHub for the latest
// release, the same place the desktop updates from. The new APK opens in the
// browser to download, and Android's own installer installs it over this one
// (same signature, so chats and keys stay). No install permission is asked
// for, and nothing is installed without you tapping Install.

import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:package_info_plus/package_info_plus.dart';

import 'store.dart';

const releasesApi = 'https://api.github.com/repos/jarvissystem20324/jarvis/releases/latest';
const apkName = 'JARVIS-Android.apk';

class Update {
  Update(this.version, this.title, this.notes, this.apkUrl, this.size);
  final String version, title, notes, apkUrl;
  final int size;
}

/// "v15.0.1" → [15, 0, 1]
List<int> versionParts(String v) =>
    RegExp(r'\d+').allMatches(v).take(4).map((m) => int.parse(m.group(0)!)).toList();

/// Is `latest` newer than `current`? 15.0.10 is newer than 15.0.9.
bool isNewer(String latest, String current) {
  final a = versionParts(latest), b = versionParts(current);
  for (var i = 0; i < 4; i++) {
    final x = i < a.length ? a[i] : 0, y = i < b.length ? b[i] : 0;
    if (x != y) return x > y;
  }
  return false;
}

/// The update described by a GitHub release, if it's newer and has the Android app.
Update? updateFrom(Map<String, dynamic> release, String current) {
  final tag = '${release['tag_name'] ?? ''}';
  if (tag.isEmpty || !isNewer(tag, current) || release['draft'] == true || release['prerelease'] == true) return null;
  final assets = (release['assets'] as List? ?? []).whereType<Map>();
  final apk = assets.where((a) => a['name'] == apkName).firstOrNull;
  if (apk == null) return null;
  final url = '${apk['browser_download_url'] ?? ''}';
  if (!url.startsWith('https://github.com/')) return null;        // only ever the official releases
  return Update(tag.replaceFirst(RegExp(r'^v'), ''), '${release['name'] ?? 'JARVIS $tag'}',
      _plainNotes('${release['body'] ?? ''}'), url, (apk['size'] as num?)?.toInt() ?? 0);
}

String _plainNotes(String body) {
  final lines = body.replaceAll('\r', '').split('\n');
  if (lines.isNotEmpty && lines.first.trim().startsWith('JARVIS')) lines.removeAt(0);
  final text = lines.join('\n').replaceAll('**', '').trim();
  return text.length > 1200 ? '${text.substring(0, 1200)}…' : text;
}

Future<String> appVersion() async => (await PackageInfo.fromPlatform()).version;

/// Check GitHub. `quiet` (at start-up) checks at most once a day and skips a version you skipped.
Future<Update?> checkForUpdate({bool quiet = false, http.Client? client, String? current}) async {
  final state = await Store.readJson('updates');
  final now = DateTime.now().millisecondsSinceEpoch;
  if (quiet && now - ((state['checked'] as num?)?.toInt() ?? 0) < const Duration(hours: 20).inMilliseconds) {
    return null;
  }
  final reply = await (client ?? http.Client())
      .get(Uri.parse(releasesApi), headers: {'Accept': 'application/vnd.github+json'})
      .timeout(const Duration(seconds: 20));
  if (reply.statusCode != 200) throw Exception('GitHub answered ${reply.statusCode}');
  state['checked'] = now;
  await Store.writeJson('updates', state);
  final update = updateFrom(Map<String, dynamic>.from(jsonDecode(reply.body)), current ?? await appVersion());
  if (update != null && quiet && state['skipped'] == update.version) return null;
  return update;
}

Future<void> skipVersion(String version) async {
  final state = await Store.readJson('updates');
  state['skipped'] = version;
  await Store.writeJson('updates', state);
}
