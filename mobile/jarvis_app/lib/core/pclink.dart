// Phone to PC (15.4.21q2): send a job to JARVIS on your PC, watch it, answer
// its questions, and get the result back. The other side is jarvis/pclink.py.
//
// Everything is encrypted with the account's data key before it leaves the
// phone, like synced chats; the server passes it on and can't read it.

import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:path_provider/path_provider.dart';

import 'account.dart';
import 'crypto.dart';

class PcFile {
  PcFile(this.index, this.name, this.size, this.parts);
  final int index, size, parts;
  final String name;

  /// 0 parts: too big to send, so it is only on the PC.
  bool get here => parts > 0;
  String get sizeText => size < 1024 * 1024 ? '${(size / 1024).ceil()} KB' : '${(size / 1024 / 1024).toStringAsFixed(1)} MB';
}

/// A question from the PC: may this job do that?
class PcAsk {
  PcAsk(this.id, this.title, this.detail, this.why);
  final String id, title, detail, why;
}

class PcJob {
  PcJob(this.id, this.goal, {this.status = 'sent', this.title = '', this.progress = 0, this.steps = const [],
      this.result = '', this.error = '', this.files = const [], this.ask});
  final String id, goal, status, title, result, error;
  final double progress;
  final List<(String, String, String)> steps; // title, status, detail
  final List<PcFile> files;
  final PcAsk? ask;

  bool get finished => status == 'done' || status == 'failed' || status == 'stopped';

  factory PcJob.fromState(String id, Map<String, dynamic> s) {
    final files = <PcFile>[];
    for (final (i, f) in (s['files'] as List? ?? []).indexed) {
      if (f is Map) {
        files.add(PcFile(i, '${f['name'] ?? 'file'}', ((f['size'] ?? 0) as num).toInt(), ((f['parts'] ?? 0) as num).toInt()));
      }
    }
    final ask = s['ask'];
    return PcJob(id, '${s['goal'] ?? ''}',
        status: '${s['status'] ?? 'running'}',
        title: '${s['title'] ?? ''}',
        progress: ((s['progress'] ?? 0) as num).toDouble().clamp(0, 1),
        steps: [
          for (final row in s['steps'] as List? ?? [])
            if (row is List && row.length >= 3) ('${row[0]}', '${row[1]}', '${row[2]}')
        ],
        result: '${s['result'] ?? ''}',
        error: '${s['error'] ?? ''}',
        files: files,
        ask: ask is Map ? PcAsk('${ask['id']}', '${ask['title']}', '${ask['detail']}', '${ask['why']}') : null);
  }
}

class PcLink {
  PcLink(this.account);
  final Account account;

  Future<PcHere?> findPc() => account.findPc();

  // Photos travel as file-90 … file-92, before the job; the PC's own files start at file-0 (jarvis/photojob.py).
  static const _firstPhoto = 90, mostPhotos = 3, _piece = 1000000, _photoLimit = 6000000;
  static const oldPc = 'Update JARVIS on your PC to 17.0 or newer to send photos to it.';

  /// Send a job. [project]: for the coding agent, on the project that is open in JARVIS.
  Future<PcJob> send(String goal, {bool project = false, List<File> photos = const []}) async {
    final id = 'j${randomBytes(16).map((b) => b.toRadixString(16).padLeft(2, '0')).join()}';
    final listed = <Map<String, int>>[];
    if (photos.isNotEmpty) {
      final pc = await findPc();
      if (pc == null) throw Exception("Your PC isn't connected right now. Open JARVIS there, then try again.");
      if (!pc.photos) throw Exception(oldPc);
      for (final (i, photo) in photos.indexed) {
        final size = await photo.length();
        if (size > _photoLimit) throw Exception('This photo is too big to send. Take it again, or choose another.');
        listed.add({'index': _firstPhoto + i, 'parts': (size / _piece).ceil(), 'size': size});
      }
    }
    final server = account.serverName;
    try {
      for (final (i, photo) in photos.indexed) {
        final bytes = await photo.readAsBytes();
        for (var n = 0; n < listed[i]['parts']!; n++) {
          final piece = bytes.sublist(n * _piece, min((n + 1) * _piece, bytes.length));
          await account.linkPush(id, 'file-${_firstPhoto + i}-$n', {'data': base64Encode(piece)});
        }
      }
      // The pieces and the job have to be on the same server.
      if (photos.isNotEmpty && account.serverName != server) throw Exception('The connection changed while sending. Try again.');
      await account.linkPush(id, 'job', {
        'v': 1, 'goal': goal, 'kind': project ? 'project' : 'auto', 'at': DateTime.now().millisecondsSinceEpoch / 1000,
        if (listed.isNotEmpty) 'photos': listed,
      });
    } catch (_) {
      if (photos.isNotEmpty) {
        try {
          await account.linkDelete(id);
        } catch (_) {/* they are deleted after a day anyway */}
      }
      rethrow;
    }
    return PcJob(id, goal.isEmpty ? 'Type up my photos' : goal);
  }

  /// Every job of the last day, newest first.
  Future<List<PcJob>> jobs() async {
    final rows = await account.linkPull(['job', 'state']);
    final known = {for (final r in rows) if (r['part'] == 'state') r['job']};
    return [
      for (final r in rows)
        if (r['part'] == 'state')
          PcJob.fromState(r['job'], r['payload'])
        else if (!known.contains(r['job']))
          PcJob(r['job'], '${r['payload']['goal'] ?? ''}')
    ];
  }

  /// How one job is doing, or null when the PC hasn't said anything about it yet.
  Future<PcJob?> check(String id) async {
    final rows = await account.linkPull(['state'], job: id);
    return rows.isEmpty ? null : PcJob.fromState(id, rows.first['payload']);
  }

  Future<void> answer(PcJob job, PcAsk ask, bool allow) =>
      account.linkPush(job.id, 'answer', {'ask': ask.id, 'allow': allow});

  Future<void> stop(PcJob job) => account.linkPush(job.id, 'stop', {'v': 1});

  Future<void> forget(PcJob job) => account.linkDelete(job.id);

  /// Put a file's pieces together and keep it in the app's own folder; Share sends it anywhere.
  Future<File> download(PcJob job, PcFile file, {Directory? into}) async {
    final bytes = <int>[];
    for (var n = 0; n < file.parts; n++) {
      final rows = await account.linkPull(['file-${file.index}-$n'], job: job.id);
      if (rows.isEmpty) throw Exception('This file is no longer on its way. It is still on your PC, in Artifacts.');
      bytes.addAll(base64Decode('${rows.first['payload']['data']}'));
    }
    if (bytes.length != file.size) throw Exception('The file came through incomplete. Try again.');
    final folder = Directory('${(into ?? await getApplicationSupportDirectory()).path}/from-pc/${job.id}');
    await folder.create(recursive: true);
    return File('${folder.path}/${safeName(file.name)}').writeAsBytes(bytes);
  }
}

/// A file name that can't point outside its folder.
String safeName(String name) {
  final clean = name.replaceAll(RegExp(r'[\\/:*?"<>|\x00-\x1f]'), '_').replaceAll(RegExp(r'^\.+'), '').trim();
  return clean.isEmpty ? 'file' : clean;
}
