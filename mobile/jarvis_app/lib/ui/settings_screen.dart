// Settings: your AI keys (stored in Android's encrypted storage) and the
// optional JARVIS account.

import 'package:flutter/material.dart';

import '../core/account.dart';
import '../core/store.dart';
import '../core/updates.dart';
import 'account_screen.dart';
import 'theme.dart';
import 'update_prompt.dart';

const _labels = {
  'GROQ_API_KEY': 'Groq (free) — console.groq.com/keys',
  'GEMINI_API_KEY': 'Google Gemini (free) — aistudio.google.com/apikey',
  'OPENROUTER_API_KEY': 'OpenRouter (free tier) — openrouter.ai/keys',
  'INCEPTION_API_KEY': 'Inception Mercury',
  'NVIDIA_API_KEY': 'NVIDIA NIM (free)',
  'MISTRAL_API_KEY': 'Mistral',
  'CLOUDFLARE_API_TOKEN': 'Cloudflare token (free, for pictures)',
  'CLOUDFLARE_ACCOUNT_ID': 'Cloudflare account ID (for pictures)',
  'POLLINATIONS_API_KEY': 'Pollinations key (free, for pictures) — enter.pollinations.ai',
};

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  final _fields = {for (final k in _labels.keys) k: TextEditingController()};
  Account? _account;
  String _saved = '';
  String _version = '';
  String _updateStatus = '';
  bool _checking = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final keys = await Store.keys();
    final account = await Account.load();
    final version = await appVersion();
    setState(() {
      _version = version;
      for (final e in _fields.entries) {
        e.value.text = keys[e.key] ?? '';
      }
      _account = account;
    });
  }

  Future<void> _save() async {
    final keys = await Store.keys();
    for (final e in _fields.entries) {
      final v = e.value.text.trim();
      v.isEmpty ? keys.remove(e.key) : keys[e.key] = v;
    }
    await Store.saveKeys(keys);
    setState(() => _saved = 'Saved on this phone.');
  }

  Future<void> _checkNow() async {
    setState(() {
      _checking = true;
      _updateStatus = 'Checking…';
    });
    try {
      final update = await checkForUpdate();
      setState(() => _updateStatus = update == null ? 'You have the latest JARVIS.' : 'JARVIS ${update.version} is available.');
      if (update != null && mounted) await showUpdate(context, update);
    } catch (e) {
      setState(() => _updateStatus = "Couldn't check: no connection to GitHub.");
    } finally {
      if (mounted) setState(() => _checking = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final account = _account;
    return Scaffold(
      appBar: AppBar(title: const Text('Settings')),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        Card(
          color: panel,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
          child: ListTile(
            leading: const Icon(Icons.sync, color: accent),
            title: Text(account?.signedIn == true ? 'JARVIS account: ${account!.email}' : 'JARVIS account (optional)'),
            subtitle: Text(account?.signedIn == true
                ? 'Your chats and keys sync with your PC, encrypted.'
                : 'Bring your chats and keys from your PC. JARVIS works fully without one.'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () async {
              await Navigator.push(context, MaterialPageRoute(builder: (_) => const AccountScreen()));
              await _load();
            },
          ),
        ),
        const SizedBox(height: 12),
        Card(
          color: panel,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
          child: ListTile(
            leading: const Icon(Icons.system_update, color: accent),
            title: Text('JARVIS ${_version.isEmpty ? '' : _version}'),
            subtitle: Text(_updateStatus.isEmpty ? 'Checks for updates once a day.' : _updateStatus),
            trailing: TextButton(onPressed: _checking ? null : _checkNow, child: const Text('Check now')),
          ),
        ),
        const SizedBox(height: 20),
        const Text('Your AI keys', style: TextStyle(color: accent, fontSize: 18, fontWeight: FontWeight.bold)),
        const Padding(
          padding: EdgeInsets.only(top: 4, bottom: 12),
          child: Text('One free key is enough to start. They stay in this phone\'s encrypted storage.',
              style: TextStyle(color: muted)),
        ),
        for (final e in _labels.entries)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: TextField(controller: _fields[e.key], obscureText: true,
                decoration: InputDecoration(hintText: e.value)),
          ),
        FilledButton(onPressed: _save, child: const Text('Save')),
        if (_saved.isNotEmpty)
          Padding(padding: const EdgeInsets.only(top: 8), child: Text(_saved, style: const TextStyle(color: muted))),
      ]),
    );
  }
}
