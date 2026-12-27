// "Do it on my PC": write a job, watch it, answer its questions, get the files.

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:share_plus/share_plus.dart';

import '../core/account.dart';
import '../core/pclink.dart';
import '../core/supabase.dart';
import 'theme.dart';

class PcScreen extends StatefulWidget {
  const PcScreen({super.key, this.goal = '', this.link});
  final String goal;
  final PcLink? link; // for tests

  @override
  State<PcScreen> createState() => _PcScreenState();
}

class _PcScreenState extends State<PcScreen> with WidgetsBindingObserver {
  late final _input = TextEditingController(text: widget.goal);
  PcLink? _link;
  List<PcJob> _jobs = [];
  String? _pc;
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
    if (goal.isEmpty || _sending) return;
    setState(() {
      _sending = true;
      _error = '';
    });
    await _try(() async {
      final job = await _link!.send(goal, project: _project);
      _sent = true;
      _input.clear();
      if (mounted) setState(() => _jobs = [job, ..._jobs]);
    });
    if (mounted) setState(() => _sending = false);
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
        Expanded(child: Text('$_pc is ready', style: const TextStyle(fontWeight: FontWeight.bold))),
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
          decoration: const InputDecoration(hintText: 'e.g. make a presentation about volcanoes', counterText: ''),
        ),
        const SizedBox(height: 6),
        SwitchListTile(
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
          onPressed: _pc == null || _sending || _input.text.trim().isEmpty ? null : _send,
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
