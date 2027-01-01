// "Do it on my PC": write a job, watch it, answer its questions, get the files.

import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:share_plus/share_plus.dart';

import '../core/account.dart';
import '../core/pclink.dart';
import '../core/speech.dart';
import '../core/supabase.dart';
import 'theme.dart';

class PcScreen extends StatefulWidget {
  const PcScreen({super.key, this.goal = '', this.link, this.speech, this.pickPhoto});
  final String goal;
  final PcLink? link; // for tests, like the next two
  final Speech? speech;
  final Future<File?> Function(bool camera)? pickPhoto;

  @override
  State<PcScreen> createState() => _PcScreenState();
}

class _PcScreenState extends State<PcScreen> with WidgetsBindingObserver {
  late final _input = TextEditingController(text: widget.goal);
  PcLink? _link;
  List<PcJob> _jobs = [];
  PcHere? _pc;
  late final Speech _speech = widget.speech ?? PhoneSpeech();
  bool _listening = false;
  late bool _turkish = WidgetsBinding.instance.platformDispatcher.locale.languageCode == 'tr';
  List<File> _photos = [];
  bool _loading = true, _signedIn = true, _sending = false, _project = false, _sent = false;
  String _error = '';
  Timer? _timer;
  bool _polling = false;
  int _round = 0;
  final _answered = <String>{};

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _start();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _timer?.cancel();
    if (_listening) unawaited(_speech.stop());
    _input.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // Nothing is asked of the server while the app is in the background.
    if (state == AppLifecycleState.resumed) {
      _reload();
    } else {
      _timer?.cancel();
    }
  }

  Future<void> _start() async {
    _link = widget.link ?? PcLink(await Account.load());
    unawaited(_lostPhoto());
    await _reload();
  }

  /// The PC and the whole list; then only what is still running.
  Future<void> _reload() async {
    final link = _link;
    if (link == null) return;
    if (!link.account.signedIn) {
      if (mounted) {
        setState(() {
          _signedIn = false;
          _loading = false;
        });
      }
      return;
    }
    try {
      final pc = await link.findPc();
      final jobs = await link.jobs();
      if (!mounted) return;
      setState(() {
        _pc = pc;
        _jobs = jobs;
        _error = '';
        _signedIn = true;
      });
    } catch (e) {
      if (mounted) setState(() => _error = _words(e));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
    _timer?.cancel();
    if (mounted) _timer = Timer.periodic(const Duration(milliseconds: 2500), (_) => _poll());
  }

  Future<void> _poll() async {
    if (_polling || !mounted) return;
    _polling = true;
    _round++;
    try {
      if (_round % 6 == 0) {
        final pc = await _link!.findPc();
        if (mounted) setState(() => _pc = pc);
      }
      for (final job in _jobs.where((j) => !j.finished).toList()) {
        final now = await _link!.check(job.id);
        if (now != null && mounted) _replace(now);
      }
      if (mounted && _error.isNotEmpty) setState(() => _error = '');
    } catch (e) {
      if (mounted) setState(() => _error = _words(e));
    } finally {
      _polling = false;
    }
  }

  void _replace(PcJob job) => setState(() => _jobs = [for (final j in _jobs) j.id == job.id ? job : j]);

  String _words(Object e) => e is AccountError ? e.message : '$e'.replaceFirst('Exception: ', '');

  Future<void> _try(Future<void> Function() work) async {
    try {
      await work();
    } catch (e) {
      if (mounted) setState(() => _error = _words(e));
    }
  }

  Future<void> _send() async {
    final goal = _input.text.trim();
    if ((goal.isEmpty && _photos.isEmpty) || _sending || _listening) return;
    setState(() {
      _sending = true;
      _error = '';
    });
    await _try(() async {
      final job = await _link!.send(goal, project: _project && _photos.isEmpty, photos: _photos);
      _sent = true;
      if (!mounted) return;
      _input.clear();
      setState(() {
        _jobs = [job, ..._jobs];
        _photos = [];
      });
    });
    if (mounted) setState(() => _sending = false);
  }

  /// Writes what is said into the box, after what is there already. Nothing is sent by itself.
  Future<void> _speak() async {
    if (_listening) return _speech.stop();
    final before = _input.text.trimRight();
    void write(String words) {
      if (mounted && words.isNotEmpty) {
        final text = before.isEmpty ? words : '$before $words';
        _input.value = TextEditingValue(text: text, selection: TextSelection.collapsed(offset: text.length));
      }
    }

    setState(() {
      _listening = true;
      _error = '';
    });
    try {
      write(await _speech.listen(turkish: _turkish, heard: write));
    } catch (e) {
      if (mounted) setState(() => _error = e is SpeechProblem ? e.message : speechWords(''));
    } finally {
      if (mounted) setState(() => _listening = false);
    }
  }

  Future<void> _addPhoto() async {
    if (!(_pc?.photos ?? false)) {
      setState(() => _error = _pc == null ? 'Connect your PC first.' : PcLink.oldPc);
      return;
    }
    final camera = await showModalBottomSheet<bool>(
      context: context,
      builder: (sheet) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          ListTile(leading: const Icon(Icons.photo_camera, color: accent), title: const Text('Take a photo'),
              onTap: () => Navigator.pop(sheet, true)),
          ListTile(leading: const Icon(Icons.photo_library, color: accent), title: const Text('Choose from my photos'),
              onTap: () => Navigator.pop(sheet, false)),
        ]),
      ),
    );
    if (camera == null) return;
    await _try(() async {
      final photo = await (widget.pickPhoto ?? _pick)(camera);
      if (photo != null && mounted && _photos.length < PcLink.mostPhotos) setState(() => _photos = [..._photos, photo]);
    });
  }

  static Future<File?> _pick(bool camera) async {
    final found = await ImagePicker().pickImage(source: camera ? ImageSource.camera : ImageSource.gallery,
        maxWidth: 2000, maxHeight: 2000, imageQuality: 85);
    return found == null ? null : File(found.path);
  }

  /// Android may close JARVIS while the camera is open, on a phone with little memory; the photo is not lost.
  Future<void> _lostPhoto() async {
    if (widget.pickPhoto != null || !Platform.isAndroid) return;
    try {
      final found = (await ImagePicker().retrieveLostData()).file;
      if (found != null && mounted) setState(() => _photos = [..._photos, File(found.path)]);
    } catch (_) {/* nothing was lost */}
  }

  Future<void> _answer(PcJob job, PcAsk ask, bool allow) async {
    setState(() => _answered.add(ask.id));
    try {
      await _link!.answer(job, ask, allow);
    } catch (e) {
      if (mounted) {
        setState(() {
          _answered.remove(ask.id); // it didn't get there: ask again
          _error = _words(e);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
        canPop: false,
        onPopInvokedWithResult: (done, _) {
          if (!done) Navigator.pop(context, _sent);
        },
        child: Scaffold(
          appBar: AppBar(title: const Text('Do it on my PC')),
          body: SafeArea(
            child: RefreshIndicator(
              onRefresh: _reload,
              child: ListView(padding: const EdgeInsets.all(16), children: [
                _where(),
                const SizedBox(height: 14),
                if (_signedIn) ..._form(),
                if (_error.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 10),
                    child: Text(_error, style: const TextStyle(color: errorColor)),
                  ),
                const SizedBox(height: 18),
                for (final job in _jobs) _JobCard(
                  key: ValueKey(job.id),
                  job: job,
                  answered: job.ask != null && _answered.contains(job.ask!.id),
                  onAnswer: (allow) => _answer(job, job.ask!, allow),
                  onStop: () => _try(() => _link!.stop(job)),
                  onForget: () => _try(() async {
                    await _link!.forget(job);
                    if (mounted) setState(() => _jobs = _jobs.where((j) => j.id != job.id).toList());
                  }),
                  onFile: (file) => _try(() async {
                    final saved = await _link!.download(job, file);
                    await SharePlus.instance.share(ShareParams(files: [XFile(saved.path)]));
                  }),
                ),
              ]),
            ),
          ),
        ),
      );

  Widget _where() {
    if (_loading) return const Center(child: Padding(padding: EdgeInsets.all(24), child: CircularProgressIndicator()));
    if (!_signedIn) {
      return const Text('Sign in to your JARVIS account first: Settings → JARVIS account. Use the same account on '
          'your PC.', style: TextStyle(color: muted));
    }
    if (_pc != null) {
      return Row(children: [
        const Icon(Icons.circle, size: 11, color: Color(0xFF22C55E)),
        const SizedBox(width: 8),
        Expanded(child: Text('${_pc!.name} is ready', style: const TextStyle(fontWeight: FontWeight.bold))),
      ]);
    }
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: panel, borderRadius: BorderRadius.circular(16)),
      child: const Text('Your PC isn\'t connected.\n\n'
          '1. Open JARVIS on your PC (16.0.0 or newer).\n'
          '2. Sign in there with this same account.\n'
          '3. Open the Phone page and switch on "Let my phone send jobs to this PC".', style: TextStyle(height: 1.4)),
    );
  }

  List<Widget> _form() => [
        TextField(
          key: const Key('pc-goal'),
          controller: _input,
          minLines: 2,
          maxLines: 6,
          maxLength: 4000,
          onChanged: (_) => setState(() {}),
          decoration: InputDecoration(counterText: '', hintText: _photos.isEmpty
              ? 'e.g. make a presentation about volcanoes' : 'e.g. make a table of these (empty: type them up)'),
        ),
        const SizedBox(height: 6),
        Row(children: [
          IconButton.filledTonal(
            tooltip: _listening ? 'Stop listening' : 'Say it',
            onPressed: _sending ? null : _speak,
            icon: Icon(_listening ? Icons.stop : Icons.mic, color: _listening ? errorColor : accent),
          ),
          for (final (label, turkish) in [('TR', true), ('EN', false)])
            TextButton(
              style: TextButton.styleFrom(minimumSize: const Size(44, 40), padding: EdgeInsets.zero),
              onPressed: _listening ? null : () => setState(() => _turkish = turkish),
              child: Text(label, style: TextStyle(color: _turkish == turkish ? accent : muted,
                  fontWeight: _turkish == turkish ? FontWeight.bold : FontWeight.normal)),
            ),
          if (_listening) const Flexible(child: Text('Listening…', style: TextStyle(color: errorColor))),
          const Spacer(),
          if (_photos.length < PcLink.mostPhotos)
            IconButton.filledTonal(
              tooltip: 'Add a photo',
              onPressed: _sending ? null : _addPhoto,
              icon: const Icon(Icons.photo_camera, color: accent),
            ),
        ]),
        if (_photos.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Wrap(spacing: 10, children: [
              for (final photo in _photos)
                Stack(children: [
                  ClipRRect(
                    borderRadius: BorderRadius.circular(12),
                    child: Image.file(photo, width: 84, height: 84, fit: BoxFit.cover, cacheWidth: 252,
                        errorBuilder: (context, error, stack) => Container(width: 84, height: 84, color: panel,
                            child: const Icon(Icons.image_outlined, color: muted))),
                  ),
                  Positioned(
                    right: 0, top: 0,
                    child: IconButton(
                      tooltip: 'Remove photo',
                      visualDensity: VisualDensity.compact,
                      style: IconButton.styleFrom(backgroundColor: Colors.black54),
                      icon: const Icon(Icons.close, size: 16, color: Colors.white),
                      onPressed: _sending ? null : () => setState(() => _photos = [for (final p in _photos) if (p != photo) p]),
                    ),
                  ),
                ]),
            ]),
          ),
        const SizedBox(height: 6),
        if (_photos.isEmpty) SwitchListTile(
          contentPadding: EdgeInsets.zero,
          value: _project,
          onChanged: (v) => setState(() => _project = v),
          title: const Text('Use the coding agent', style: TextStyle(fontSize: 14)),
          subtitle: const Text('It works on the project open in JARVIS, and shows you its plan first.',
              style: TextStyle(color: muted, fontSize: 12)),
        ),
        const SizedBox(height: 6),
        FilledButton.icon(
          key: const Key('pc-send'),
          onPressed: _pc == null || _sending || _listening || (_input.text.trim().isEmpty && _photos.isEmpty) ? null : _send,
          icon: const Icon(Icons.send),
          label: Text(_sending ? 'Sending…' : 'Send to my PC'),
        ),
      ];
}

class _JobCard extends StatelessWidget {
  const _JobCard({super.key, required this.job, required this.answered, required this.onAnswer, required this.onStop,
      required this.onForget, required this.onFile});
  final PcJob job;
  final bool answered;
  final void Function(bool allow) onAnswer;
  final VoidCallback onStop, onForget;
  final void Function(PcFile file) onFile;

  static const _labels = {
    'sent': 'Sent, waiting for your PC', 'waiting': 'Waiting for the job before it', 'planning': 'Planning',
    'running': 'Working', 'sending': 'Sending the files', 'done': 'Done', 'failed': 'Couldn\'t finish',
    'stopped': 'Stopped',
  };

  @override
  Widget build(BuildContext context) {
    final ask = job.ask;
    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: panel, borderRadius: BorderRadius.circular(16)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(child: Text(job.title.isEmpty ? job.goal : job.title, maxLines: 3, overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontWeight: FontWeight.bold))),
          IconButton(
            tooltip: job.finished ? 'Remove' : 'Stop',
            visualDensity: VisualDensity.compact,
            icon: Icon(job.finished ? Icons.close : Icons.stop_circle_outlined, color: muted),
            onPressed: job.finished ? onForget : onStop,
          ),
        ]),
        Text(_labels[job.status] ?? job.status,
            style: TextStyle(color: job.status == 'failed' ? errorColor : job.status == 'done' ? accent : muted)),
        if (!job.finished) ...[
          const SizedBox(height: 8),
          LinearProgressIndicator(value: job.progress > 0 ? job.progress : null, color: accent,
              backgroundColor: accentDim.withValues(alpha: 0.3)),
          for (final (title, status, detail) in job.steps)
            if (status == 'running' || status == 'done')
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Text('${status == 'done' ? '✓' : '▸'} $title${detail.isEmpty || status == 'done' ? '' : ': $detail'}',
                    style: const TextStyle(color: muted, fontSize: 13)),
              ),
        ],
        if (ask != null && !job.finished) ...[
          const Divider(color: accentDim, height: 26),
          Text('${ask.title}?', style: const TextStyle(color: accent, fontWeight: FontWeight.bold)),
          const SizedBox(height: 6),
          ConstrainedBox(
            constraints: const BoxConstraints(maxHeight: 260),
            child: SingleChildScrollView(child: Text(ask.detail)),
          ),
          const SizedBox(height: 6),
          Text(ask.why, style: const TextStyle(color: muted, fontSize: 12)),
          const SizedBox(height: 10),
          if (answered)
            const Text('Answer sent…', style: TextStyle(color: muted))
          else
            Row(children: [
              Expanded(child: OutlinedButton(onPressed: () => onAnswer(false), child: const Text('Deny'))),
              const SizedBox(width: 10),
              Expanded(child: FilledButton(onPressed: () => onAnswer(true), child: const Text('Allow'))),
            ]),
        ],
        if (job.finished && (job.error.isNotEmpty || job.result.isNotEmpty))
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: SelectableText(job.error.isNotEmpty ? job.error : job.result, style: const TextStyle(height: 1.4)),
          ),
        if (job.finished)
          for (final file in job.files)
            file.here
                ? TextButton.icon(
                    onPressed: () => onFile(file),
                    icon: const Icon(Icons.download, color: accent),
                    label: Text('${file.name}  (${file.sizeText})', overflow: TextOverflow.ellipsis),
                  )
                : Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text('${file.name} (${file.sizeText}) is on your PC, in Artifacts. It was too big to send.',
                        style: const TextStyle(color: muted, fontSize: 13)),
                  ),
      ]),
    );
  }
}
