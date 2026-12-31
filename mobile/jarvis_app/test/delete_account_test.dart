// Delete my account on the phone: the same rules as tests/test_delete_account.py on Windows.

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis_app/core/account.dart';
import 'package:jarvis_app/core/store.dart';
import 'package:jarvis_app/core/supabase.dart';
import 'package:jarvis_app/ui/account_screen.dart';

import 'failover_test.dart' show FakeServer, email, password, setUpServers;

class Deletable extends FakeServer {
  Deletable(super.name, this.id);
  final String id; // a new account gets a new id, as on the real servers
  bool fails = false;

  @override
  Future<Map<String, dynamic>> signIn(String email, String secret) async {
    final session = await super.signIn(email, secret);
    return {...session, 'user': {'id': '${server.name}-$email', 'account': id}};
  }

  @override
  Future<void> deleteAccount() async {
    if (down || fails) throw ServerDown('${server.name} is down (503)');
    users.remove(email);
    profiles.clear();
  }
}

Future<(Account, Deletable, Deletable)> signedIn() async {
  final (t, o) = await setUpServers(onOhio: true);
  final tokyo = Deletable('tokyo', '1'), ohio = Deletable('ohio', '2');
  tokyo.peer = ohio;
  ohio.peer = tokyo;
  tokyo.users.addAll(t.users);
  tokyo.profiles.addAll(t.profiles);
  ohio.users.addAll(o.users);
  ohio.profiles.addAll(o.profiles);
  final acct = Account({'tokyo': tokyo, 'ohio': ohio}, {});
  await acct.signIn(email, password);
  return (acct, tokyo, ohio);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    FlutterSecureStorage.setMockInitialValues({});
    Account.forgetDeleted();
  });

  test('a wrong password, or a server that is down, deletes nothing', () async {
    final (acct, tokyo, ohio) = await signedIn();
    await expectLater(acct.deleteAccount('Not-The-One-1'),
        throwsA(predicate((e) => '$e'.contains('Wrong password. Nothing was deleted'))));
    ohio.down = true;
    await expectLater(acct.deleteAccount(password), throwsA(predicate((e) => '$e'.contains('Nothing was deleted'))));
    expect(acct.signedIn, isTrue);
    expect(tokyo.users, isNotEmpty);
    expect(ohio.users, isNotEmpty);
  });

  test('stopping halfway says so, and deleting again finishes on both', () async {
    final (acct, tokyo, ohio) = await signedIn();
    tokyo.fails = true;
    await expectLater(acct.deleteAccount(password), throwsA(predicate((e) => '$e'.contains('only partly deleted'))));
    expect(acct.signedIn, isTrue);
    tokyo.fails = false;
    await acct.deleteAccount(password);
    expect(tokyo.users, isEmpty);
    expect(ohio.users, isEmpty);
    expect(acct.signedIn, isFalse);
    expect(await Store.readJson('account'), isEmpty);
  });

  testWidgets('the account screen asks for the password before deleting', (tester) async {
    await tester.runAsync(() => Store.writeJson('account', {'email': email, 'user_id': 'u1', 'data_key': 'k'}));
    await tester.pumpWidget(const MaterialApp(home: AccountScreen()));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Delete my account…'));
    await tester.pumpAndSettle();
    expect(find.textContaining("It can't be undone"), findsOneWidget);
    await tester.tap(find.text('Delete my account'));
    await tester.pumpAndSettle();
    expect(find.text('Enter your password to delete the account.'), findsOneWidget);
    await tester.tap(find.text('Keep my account'));
    await tester.pumpAndSettle();
    expect(find.text('Sync now'), findsOneWidget);
  });
}
