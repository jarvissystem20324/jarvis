// The JARVIS account on the phone — the same steps as on the PC.

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:url_launcher/url_launcher.dart';

import '../core/account.dart';
import 'theme.dart';

enum _Step { home, signUpEmail, code, password, recovery, signIn, resetEmail, resetFinish, signedIn, delete }

const privacyUrl = 'https://jarvissystem.42web.io/privacy.html';

class AccountScreen extends StatefulWidget {
  const AccountScreen({super.key});

  @override
  State<AccountScreen> createState() => _AccountScreenState();
}

class _AccountScreenState extends State<AccountScreen> {
  Account? _account;
  _Step _step = _Step.home;
  String _purpose = 'sign_up';
  String _recovery = '';
  String _message = '';
  bool _busy = false;
  bool _savedIt = false;
  final _email = TextEditingController();
  final _code = TextEditingController();
  final _pass1 = TextEditingController();
  final _pass2 = TextEditingController();
  final _recoveryInput = TextEditingController();

  @override
  void initState() {
    super.initState();
    Account.load().then((a) => setState(() {
          _account = a;
          _step = a.signedIn ? _Step.signedIn : _Step.home;
        }));
  }

  Future<void> _run(Future<void> Function(Account a) job) async {
    final account = _account;
    if (account == null || _busy) return;
    setState(() {
      _busy = true;
      _message = 'Working…';
    });
    try {
      await job(account);
      setState(() => _message = '');
    } catch (e) {
      setState(() => _message = '$e');
    } finally {
      setState(() => _busy = false);
    }
  }

  Widget _field(TextEditingController c, String hint, {bool secret = false, TextInputType? type}) => Padding(
        padding: const EdgeInsets.only(bottom: 10),
        child: TextField(controller: c, obscureText: secret, keyboardType: type,
            decoration: InputDecoration(hintText: hint)),
      );

  Widget _primary(String text, VoidCallback onTap) =>
      Padding(padding: const EdgeInsets.only(top: 6), child: FilledButton(onPressed: _busy ? null : onTap, child: Text(text)));

  Widget _secondary(String text, VoidCallback onTap) =>
      Padding(padding: const EdgeInsets.only(top: 4), child: TextButton(onPressed: _busy ? null : onTap, child: Text(text)));

  List<Widget> _screen() {
    final a = _account;
    switch (_step) {
      case _Step.home:
        return [
          _title('JARVIS account', 'Optional. An account syncs your chats and API keys with your PC — encrypted on '
              'your device first, so not even the JARVIS server can read them.'),
          _primary('Create an account', () => setState(() => _step = _Step.signUpEmail)),
          _secondary('I have an account — sign in', () => setState(() => _step = _Step.signIn)),
          _secondary('Forgot my password', () => setState(() => _step = _Step.resetEmail)),
          _privacy(),
        ];
      case _Step.signUpEmail:
        return [
          _title('Create your account', "Step 1 of 3: we'll email you a 6-digit code."),
          _field(_email, 'Email address', type: TextInputType.emailAddress),
          _primary('Send code', () => _run((a) async {
                await a.startSignUp(_email.text);
                _purpose = 'sign_up';
                setState(() => _step = _Step.code);
              })),
          _secondary('Back', () => setState(() => _step = _Step.home)),
          _privacy(),
        ];
      case _Step.code:
        return [
          _title('Check your email', 'Enter the 6-digit code we sent to ${a?.email}. Check spam too.'),
          _field(_code, '123456', type: TextInputType.number),
          _primary('Continue', () => _run((a) async {
                await a.confirmCode(_code.text);
                setState(() => _step = _purpose == 'sign_up' ? _Step.password : _Step.resetFinish);
              })),
        ];
      case _Step.password:
        return [
          _title('Create a password', 'Step 3 of 3: at least 10 characters. It never leaves this phone.'),
          _field(_pass1, 'Password', secret: true),
          _field(_pass2, 'Password again', secret: true),
          _primary('Create account', () {
            if (_pass1.text != _pass2.text) return setState(() => _message = "The two passwords don't match.");
            _run((a) async {
              _recovery = await a.createPassword(_pass1.text);
              setState(() => _step = _Step.recovery);
            });
          }),
        ];
      case _Step.recovery:
        return [
          _title('Save your recovery code', 'If you forget your password, this code is the only way to open your '
              'synced data. Shown only now.'),
          SelectableText(_recovery, textAlign: TextAlign.center,
              style: const TextStyle(fontFamily: 'monospace', fontSize: 20, color: accent)),
          _secondary('Copy', () {
            Clipboard.setData(ClipboardData(text: _recovery));
            setState(() => _message = 'Copied. Paste it somewhere safe.');
          }),
          CheckboxListTile(value: _savedIt, onChanged: (v) => setState(() => _savedIt = v ?? false),
              title: const Text("I've saved my recovery code")),
          _primary('Done', () {
            if (!_savedIt) return setState(() => _message = 'Tick the box once the code is saved.');
            setState(() => _step = _Step.signedIn);
          }),
        ];
      case _Step.signIn:
        return [
          _title('Sign in', 'Your chats and keys from your PC come here, encrypted.'),
          _field(_email, 'Email address', type: TextInputType.emailAddress),
          _field(_pass1, 'Password', secret: true),
          _primary('Sign in', () => _run((a) async {
                await a.signIn(_email.text, _pass1.text);
                await a.sync();
                setState(() => _step = _Step.signedIn);
              })),
          _secondary('Back', () => setState(() => _step = _Step.home)),
        ];
      case _Step.resetEmail:
        return [
          _title('Forgot your password', "We'll email a code; then your recovery code unlocks your data."),
          _field(_email, 'Email address', type: TextInputType.emailAddress),
          _primary('Send code', () => _run((a) async {
                await a.startReset(_email.text);
                _purpose = 'reset';
                setState(() => _step = _Step.code);
              })),
          _secondary('Back', () => setState(() => _step = _Step.home)),
        ];
      case _Step.resetFinish:
        return [
          _title('New password', "Enter your recovery code and a new password. You'll get a new recovery code."),
          _field(_recoveryInput, 'Recovery code (XXXX-XXXX-…)'),
          _field(_pass1, 'New password', secret: true),
          _field(_pass2, 'New password again', secret: true),
          _primary('Set new password', () {
            if (_pass1.text != _pass2.text) return setState(() => _message = "The two passwords don't match.");
            _run((a) async {
              _recovery = await a.finishReset(_recoveryInput.text, _pass1.text);
              setState(() => _step = _Step.recovery);
            });
          }),
        ];
      case _Step.signedIn:
        final last = a?.state['last_sync_at'];
        final when = last == null ? 'not yet' : DateTime.fromMillisecondsSinceEpoch((last as int) * 1000).toString().substring(0, 16);
        return [
          _title('JARVIS account', 'Signed in as ${a?.email}\nLast sync: $when'),
          _primary('Sync now', () => _run((a) async {
                final (pulled, pushed) = await a.sync();
                setState(() => _message = 'Synced: $pulled came in, $pushed went up.');
              })),
          _secondary('Sign out', () => _run((a) async {
                await a.signOut();
                setState(() {
                  _step = _Step.home;
                  _message = 'Signed out. Your chats and keys stay on this phone.';
                });
              })),
          _privacy(),
          Padding(
            padding: const EdgeInsets.only(top: 20),
            child: TextButton(
              style: TextButton.styleFrom(foregroundColor: errorColor),
              onPressed: _busy ? null : () => setState(() {
                    _pass1.clear();
                    _message = '';
                    _step = _Step.delete;
                  }),
              child: const Text('Delete my account…'),
            ),
          ),
        ];
      case _Step.delete:
        return [
          _title('Delete your account?', 'This deletes ${a?.email} from the JARVIS servers for good: your synced '
              "chats and keys, your usage and your plan, Pro included. It can't be undone.\n\n"
              'The chats and keys on this phone and your other devices stay there.\n\n'
              'To confirm, type your JARVIS password.'),
          _field(_pass1, 'Your JARVIS password', secret: true),
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: FilledButton(
              style: FilledButton.styleFrom(backgroundColor: const Color(0xFFB91C1C), foregroundColor: Colors.white),
              onPressed: _busy ? null : _delete,
              child: const Text('Delete my account'),
            ),
          ),
          _secondary('Keep my account', () => setState(() {
                _pass1.clear();
                _message = '';
                _step = _Step.signedIn;
              })),
        ];
    }
  }

  Future<void> _delete() async {
    if (_pass1.text.isEmpty) return setState(() => _message = 'Enter your password to delete the account.');
    var done = false;
    await _run((a) async {
      await a.deleteAccount(_pass1.text);
      done = true;
    });
    if (!done || !mounted) return;
    setState(() {
      _pass1.clear();
      _step = _Step.home;
      _message = 'Your account is deleted. The chats and keys on this phone are still here.';
    });
  }

  Widget _privacy() => _secondary('Privacy Policy',
      () => launchUrl(Uri.parse(privacyUrl), mode: LaunchMode.externalApplication));

  Widget _title(String title, String note) => Padding(
        padding: const EdgeInsets.only(bottom: 16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title, style: const TextStyle(color: accent, fontSize: 24, fontWeight: FontWeight.bold)),
          const SizedBox(height: 6),
          Text(note, style: const TextStyle(color: muted)),
        ]),
      );

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('JARVIS account')),
        body: _account == null
            ? const Center(child: CircularProgressIndicator())
            : ListView(padding: const EdgeInsets.all(20), children: [
                ..._screen(),
                if (_message.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 12),
                    child: Text(_message,
                        style: TextStyle(color: _message.startsWith('Working') || _message.startsWith('Synced') ||
                                _message.startsWith('Copied') || _message.startsWith('Signed out') ||
                                _message.startsWith('Your account is deleted')
                            ? muted : errorColor)),
                  ),
              ]),
      );
}
