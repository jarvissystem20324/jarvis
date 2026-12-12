// The phone must compute exactly what the PC computes. These values were made
// by jarvis/account.py (Windows); if any test here fails, synced data could not
// move between the two.

import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis_app/core/crypto.dart';

List<int> hex(String h) => [for (var i = 0; i < h.length; i += 2) int.parse(h.substring(i, i + 2), radix: 16)];

void main() {
  test('the salt matches the desktop', () async {
    expect(await emailSalt(' Ada@Example.com '), hex('88db9e67627e402be8564b92b37da525'));
  });

  test('keys from email and password match the desktop', () async {
    final keys = await derive('ada@example.com', 'Correct-Horse-9');
    expect(keys.auth, 'V0NI43fIOngJMSyabyXpXWxDdEnTdUi-RHvWVI5a3CA');
    expect(keys.enc, hex('82427e4aa715f0ec4f22803a9dbc6fce5fe33e29976615ba825277aef7c44fd2'));
  }, timeout: const Timeout(Duration(minutes: 2)));

  test('the wrapped data key matches the desktop byte for byte', () async {
    final enc = hex('82427e4aa715f0ec4f22803a9dbc6fce5fe33e29976615ba825277aef7c44fd2');
    final dataKey = hex('000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f');
    final wrapped = await wrap(enc, dataKey, 'jarvis-data-key-v1', nonce: hex('000102030405060708090a0b'));
    expect(wrapped, 'AAECAwQFBgcICQoL9dvq3Ios4_8l7JRqxaki-gnpCl_r2L6jbA4813S1eI_J5Fuav9XrXRq3H7_nR6su');
    expect(await unwrap(enc, wrapped, 'jarvis-data-key-v1'), dataKey);
  });

  test('a chat encrypted on the PC opens on the phone', () async {
    final dataKey = hex('000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f');
    final opened = await openItem(dataKey, 'chat', 'main',
        'PCC7fraWo3zoMrWxkbIDT_G561HSQX9eTRSA9z9FIJBif8CIyq9muk6EXYDt9UBZjDhC8Aer1tmFIBumHsFwNdNitddusg',
        'AAECAwQFBgcICQoL');
    expect(jsonEncode(opened), jsonEncode({'messages': [{'role': 'user', 'content': 'merhaba'}]}));
  });

  test('the wrong slot does not open (a chat cannot be swapped for another)', () async {
    final dataKey = hex('000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f');
    expect(
        () => openItem(dataKey, 'chat', 'other',
            'PCC7fraWo3zoMrWxkbIDT_G561HSQX9eTRSA9z9FIJBif8CIyq9muk6EXYDt9UBZjDhC8Aer1tmFIBumHsFwNdNitddusg',
            'AAECAwQFBgcICQoL'),
        throwsA(anything));
  });

  test('recovery codes are 24 easy characters in groups of four', () {
    final code = newRecoveryCode();
    expect(RegExp(r'^([A-HJ-NP-Z2-9]{4}-){5}[A-HJ-NP-Z2-9]{4}$').hasMatch(code), isTrue);
  });
}
