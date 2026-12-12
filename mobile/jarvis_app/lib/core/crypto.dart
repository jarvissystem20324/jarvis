// JARVIS account crypto — the exact same steps as jarvis/account.py on Windows,
// so the phone and the PC read each other's synced data.
//
//   master  = Argon2id(password, salt = sha256("jarvis-account-v1|" + email)[:16],
//                      3 passes, 64 MiB, 4 lanes, 32 bytes)
//   auth    = base64url(HKDF-SHA256(master, info "jarvis-auth-v1"))   → sent as the "password"
//   enc     = HKDF-SHA256(master, info "jarvis-enc-v1")               → never leaves the phone
//   wrapped = base64url(nonce12 || AES-256-GCM(enc, data key, aad "jarvis-data-key-v1"))
//   item    = AES-256-GCM(data key, json, aad "<kind>:<item_id>")
//
// test/crypto_test.dart checks these against values made by the desktop code.

import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:cryptography/cryptography.dart';

String b64(List<int> data) => base64Url.encode(data).replaceAll('=', '');

Uint8List unb64(String text) {
  final pad = (4 - text.length % 4) % 4;
  return base64Url.decode(text + '=' * pad);
}

class Keys {
  Keys(this.auth, this.enc);
  final String auth;
  final List<int> enc;
}

Future<List<int>> emailSalt(String email) async {
  final digest = await Sha256().hash(utf8.encode('jarvis-account-v1|${email.trim().toLowerCase()}'));
  return digest.bytes.sublist(0, 16);
}

Future<List<int>> argon(String secret, List<int> salt) async {
  final algorithm = Argon2id(parallelism: 4, memory: 65536, iterations: 3, hashLength: 32);
  final key = await algorithm.deriveKey(secretKey: SecretKey(utf8.encode(secret)), nonce: salt);
  return key.extractBytes();
}

Future<List<int>> _hkdf(List<int> master, String info) async {
  final hkdf = Hkdf(hmac: Hmac.sha256(), outputLength: 32);
  final key = await hkdf.deriveKey(secretKey: SecretKey(master), nonce: const <int>[], info: utf8.encode(info));
  return key.extractBytes();
}

Future<Keys> derive(String email, String password) async {
  final master = await argon(password, await emailSalt(email));
  return Keys(b64(await _hkdf(master, 'jarvis-auth-v1')), await _hkdf(master, 'jarvis-enc-v1'));
}

final _aes = AesGcm.with256bits();
final _random = Random.secure();

List<int> randomBytes(int n) => List<int>.generate(n, (_) => _random.nextInt(256));

Future<String> wrap(List<int> key, List<int> secret, String label, {List<int>? nonce}) async {
  final n = nonce ?? randomBytes(12);
  final box = await _aes.encrypt(secret, secretKey: SecretKey(key), nonce: n, aad: utf8.encode(label));
  return b64([...n, ...box.cipherText, ...box.mac.bytes]);
}

Future<List<int>> unwrap(List<int> key, String blob, String label) async {
  final raw = unb64(blob);
  final box = SecretBox(raw.sublist(12, raw.length - 16), nonce: raw.sublist(0, 12), mac: Mac(raw.sublist(raw.length - 16)));
  return _aes.decrypt(box, secretKey: SecretKey(key), aad: utf8.encode(label));
}

/// (ciphertext, nonce) for one synced thing, bound to its kind and id.
Future<(String, String)> sealItem(List<int> dataKey, String kind, String itemId, Object payload) async {
  final nonce = randomBytes(12);
  final box = await _aes.encrypt(utf8.encode(jsonEncode(payload)), secretKey: SecretKey(dataKey), nonce: nonce,
      aad: utf8.encode('$kind:$itemId'));
  return (b64([...box.cipherText, ...box.mac.bytes]), b64(nonce));
}

Future<Object?> openItem(List<int> dataKey, String kind, String itemId, String ciphertext, String nonce) async {
  final raw = unb64(ciphertext);
  final box = SecretBox(raw.sublist(0, raw.length - 16), nonce: unb64(nonce), mac: Mac(raw.sublist(raw.length - 16)));
  final plain = await _aes.decrypt(box, secretKey: SecretKey(dataKey), aad: utf8.encode('$kind:$itemId'));
  return jsonDecode(utf8.decode(plain));
}

String newRecoveryCode() {
  const alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  final raw = List.generate(24, (_) => alphabet[_random.nextInt(alphabet.length)]).join();
  return [for (var i = 0; i < 24; i += 4) raw.substring(i, i + 4)].join('-');
}

Future<List<int>> recoveryKey(String code, List<int> salt) =>
    argon(code.replaceAll('-', '').trim().toUpperCase(), salt);

Future<String> digest(Object? payload) async =>
    b64((await Sha256().hash(utf8.encode(jsonEncode(payload)))).bytes);
