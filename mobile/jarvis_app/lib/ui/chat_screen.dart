// The chat: your messages in rounded bubbles on the right, JARVIS's answers as
// clean text, like the desktop's Modern look. Chats are listed in the drawer.

import 'dart:async';

import 'package:flutter/material.dart';

import '../core/account.dart';
import '../core/ai.dart';
import '../core/store.dart';
import '../core/updates.dart';
import 'images_screen.dart';
import 'pc_screen.dart';
import 'settings_screen.dart';
import 'theme.dart';
import 'update_prompt.dart';

class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key});

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  List<Map<String, dynamic>> _chats = [];
  String _chatId = 'phone-${DateTime.now().millisecondsSinceEpoch}';
  List<Map<String, String>> _messages = [];
  Mode _mode = modes[1];
  bool _busy = false;
  String _status = '';

  @override
  void initState() {
    super.initState();
    _loadChats();
    _autoSync();
    _checkUpdate();
  }

  // Once a day, quietly: a newer JARVIS on GitHub gets a short note with what's new.
  Future<void> _checkUpdate() async {
    try {
      final update = await checkForUpdate(quiet: true);
      if (update != null && mounted) await showUpdate(context, update);
    } catch (_) {/* offline: try again tomorrow */}
  }

  Future<void> _openImages([String prompt = '']) async {
    await Navigator.push(context, MaterialPageRoute(builder: (_) => ImagesScreen(prompt: prompt)));
  }

  Future<void> _openPc([String goal = '']) async {
    final sent = await Navigator.push<bool>(context, MaterialPageRoute(builder: (_) => PcScreen(goal: goal)));
    if (sent == true && _input.text.trim() == goal) _input.clear();
  }

  Future<void> _loadChats() async {
    final chats = await Store.chats();
    if (mounted) setState(() => _chats = chats);
  }

  Future<void> _autoSync() async {
    final account = await Account.load();
    if (!account.signedIn) return;
    try {
      final (pulled, pushed) = await account.sync();
      if (mounted && pulled + pushed > 0) setState(() => _status = 'Synced: $pulled in, $pushed up');
      await _loadChats();
    } catch (_) {/* quietly: the next start tries again */}
  }

  void _open(Map<String, dynamic> chat) {
    final raw = (chat['messages'] as List? ?? []);
    setState(() {
      _chatId = '${chat['_id']}';
      _messages = [
        for (final m in raw)
          if (m is Map && (m['role'] == 'user' || m['role'] == 'assistant') && m['content'] is String)
            {'role': '${m['role']}', 'content': '${m['content']}'}
      ];
    });
    Navigator.pop(context);
    _toBottom();
  }

  Future<void> _delete(Map<String, dynamic> chat) async {
    final id = '${chat['_id']}';
    if (_busy && id == _chatId) return; // its answer is still on the way and would save it again
    final signedIn = (await Account.load()).signedIn;
    if (!mounted) return;
    final sure = await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: const Text('Delete this chat?'),
        content: Text('"${chat['name'] ?? id}"\n\n'
            "${signedIn ? "It's also deleted from your JARVIS account and your other devices. " : ''}"
            "This can't be undone."),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Cancel')),
          TextButton(
            onPressed: () => Navigator.pop(dialog, true),
            child: const Text('Delete', style: TextStyle(color: Colors.redAccent)),
          ),
        ],
      ),
    );
    if (sure != true) return;
    await Store.deleteChat(id);
    if (mounted && id == _chatId) _newChat();
    await _loadChats();
    unawaited(_autoSync());
  }

  void _newChat() {
    setState(() {
      _chatId = 'phone-${DateTime.now().millisecondsSinceEpoch}';
      _messages = [];
    });
  }

  Future<void> _save() async {
    final title = _messages.isEmpty ? 'New chat' : _messages.first['content']!;
    await Store.writeChat(_chatId, {
      'name': title.length > 40 ? '${title.substring(0, 40)}…' : title,
      'saved': DateTime.now().toIso8601String().substring(0, 19),
      'mode': _mode.id, 'code_mode': false, 'summary': '', 'instructions': '',
      'messages': _messages,
    });
    await _loadChats();
  }

  void _toBottom() => WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_scroll.hasClients) _scroll.animateTo(_scroll.position.maxScrollExtent,
            duration: const Duration(milliseconds: 250), curve: Curves.easeOut);
      });

  Future<void> _send() async {
    final text = _input.text.trim();
    if (text.isEmpty || _busy) return;
    // "/image a cat astronaut" goes straight to Image Gen with the description filled in.
    final image = RegExp(r'^/(?:image|img|draw)\s*(.*)$', caseSensitive: false, dotAll: true).firstMatch(text);
    if (image != null) {
      _input.clear();
      await _openImages(image.group(1)!.trim());
      return;
    }
    _input.clear();
    setState(() {
      _messages.add({'role': 'user', 'content': text});
      _busy = true;
      _status = '';
    });
    _toBottom();
    try {
      final reply = await ask(_messages.length > 30 ? _messages.sublist(_messages.length - 30) : _messages,
          _mode, await Store.keys());
      setState(() => _messages.add({'role': 'assistant', 'content': reply.text}));
    } catch (e) {
      setState(() => _status = '$e'.replaceFirst('Exception: ', ''));
    } finally {
      setState(() => _busy = false);
      _toBottom();
      unawaited(_save());
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(
          title: const Text('JARVIS', style: TextStyle(color: accent, fontWeight: FontWeight.bold)),
          actions: [
            PopupMenuButton<Mode>(
              initialValue: _mode,
              onSelected: (m) => setState(() => _mode = m),
              itemBuilder: (_) => [
                for (final m in modes)
                  PopupMenuItem(value: m, child: Text('${m.label} — ${m.blurb}')),
              ],
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 12),
                child: Row(children: [
                  const Icon(Icons.bolt, color: accent, size: 18),
                  Text(' ${_mode.label} ▾', style: const TextStyle(color: textColor)),
                ]),
              ),
            ),
            IconButton(
              tooltip: 'Image Gen',
              icon: const Icon(Icons.image_outlined),
              onPressed: () => _openImages(_input.text.trim()),
            ),
            IconButton(
              icon: const Icon(Icons.settings_outlined),
              onPressed: () async {
                await Navigator.push(context, MaterialPageRoute(builder: (_) => const SettingsScreen()));
                await _loadChats();
              },
            ),
          ],
        ),
        drawer: Drawer(
          child: SafeArea(
            child: Column(children: [
              ListTile(
                leading: const Icon(Icons.add, color: accent),
                title: const Text('New chat'),
                onTap: () {
                  _newChat();
                  Navigator.pop(context);
                },
              ),
              ListTile(
                leading: const Icon(Icons.image_outlined, color: accent),
                title: const Text('Image Gen'),
                onTap: () {
                  Navigator.pop(context);
                  _openImages();
                },
              ),
              ListTile(
                leading: const Icon(Icons.computer, color: accent),
                title: const Text('Do it on my PC'),
                onTap: () {
                  Navigator.pop(context);
                  _openPc();
                },
              ),
              const Divider(color: accentDim),
              Expanded(
                child: ListView(children: [
                  for (final chat in _chats)
                    ListTile(
                      title: Text('${chat['name'] ?? chat['_id']}', maxLines: 1, overflow: TextOverflow.ellipsis),
                      selected: chat['_id'] == _chatId,
                      trailing: IconButton(
                        tooltip: 'Delete chat',
                        icon: const Icon(Icons.delete_outline, size: 20, color: muted),
                        onPressed: () => _delete(chat),
                      ),
                      onTap: () => _open(chat),
                    ),
                ]),
              ),
            ]),
          ),
        ),
        body: SafeArea(
          child: Column(children: [
            Expanded(
              child: _messages.isEmpty
                  ? const Center(
                      child: Padding(
                        padding: EdgeInsets.all(32),
                        child: Text('How can I help?', style: TextStyle(color: muted, fontSize: 22)),
                      ),
                    )
                  : ListView.builder(
                      controller: _scroll,
                      padding: const EdgeInsets.all(16),
                      itemCount: _messages.length + (_busy ? 1 : 0),
                      itemBuilder: (_, i) {
                        if (i == _messages.length) return const _Typing();
                        final m = _messages[i];
                        return m['role'] == 'user' ? _Bubble(m['content']!) : _Answer(m['content']!);
                      },
                    ),
            ),
            if (_status.isNotEmpty)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
                child: Text(_status, style: const TextStyle(color: muted, fontSize: 12)),
              ),
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 4, 12, 12),
              child: Row(children: [
                IconButton(
                  tooltip: 'Do it on my PC',
                  icon: const Icon(Icons.computer, color: accent),
                  onPressed: () => _openPc(_input.text.trim()),
                ),
                Expanded(
                  child: TextField(
                    controller: _input,
                    minLines: 1,
                    maxLines: 5,
                    textInputAction: TextInputAction.send,
                    onSubmitted: (_) => _send(),
                    decoration: const InputDecoration(hintText: 'Ask JARVIS anything…'),
                  ),
                ),
                const SizedBox(width: 8),
                IconButton.filled(
                  onPressed: _busy ? null : _send,
                  style: IconButton.styleFrom(backgroundColor: accentDim),
                  icon: const Icon(Icons.arrow_upward, color: textColor),
                ),
              ]),
            ),
          ]),
        ),
      );
}

class _Bubble extends StatelessWidget {
  const _Bubble(this.text);
  final String text;

  @override
  Widget build(BuildContext context) => Align(
        alignment: Alignment.centerRight,
        child: Container(
          margin: const EdgeInsets.only(left: 48, top: 8, bottom: 8),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          decoration: BoxDecoration(color: panel, borderRadius: BorderRadius.circular(20)),
          child: SelectableText(text, style: const TextStyle(color: textColor, fontSize: 15)),
        ),
      );
}

class _Answer extends StatelessWidget {
  const _Answer(this.text);
  final String text;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: SelectableText(text, style: const TextStyle(color: textColor, fontSize: 15, height: 1.4)),
      );
}

class _Typing extends StatefulWidget {
  const _Typing();

  @override
  State<_Typing> createState() => _TypingState();
}

class _TypingState extends State<_Typing> with SingleTickerProviderStateMixin {
  late final _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 900))..repeat();

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 12),
        child: AnimatedBuilder(
          animation: _c,
          builder: (_, __) {
            final step = (_c.value * 3).floor();
            return Row(children: [
              for (var i = 0; i < 3; i++)
                Padding(
                  padding: const EdgeInsets.only(right: 6),
                  child: Icon(Icons.circle, size: 9, color: i == step ? accent : accentDim),
                ),
            ]);
          },
        ),
      );
}
