@TestOn('browser')
library;

import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_core/src/auth/trinco_entre_separadores.dart';

/// Só no browser (`flutter test --platform chrome test/trinco_web_test.dart`): usa a Web
/// Locks API a sério. No VM o `melos test` salta-o.
void main() {
  test('os refresh não se sobrepõem e os erros chegam como são', () async {
    final registo = <String>[];
    Future<int> passo(String id) async {
      registo.add('$id+');
      await Future<void>.delayed(const Duration(milliseconds: 20));
      registo.add('$id-');
      return id.length;
    }

    final r = await Future.wait([
      comTrincoEntreSeparadores('kixi.teste', () => passo('a')),
      comTrincoEntreSeparadores('kixi.teste', () => passo('bb')),
    ]);
    expect(r, [1, 2]);
    expect(registo, ['a+', 'a-', 'bb+', 'bb-']);

    await expectLater(
      comTrincoEntreSeparadores<void>(
        'kixi.teste',
        () async => throw StateError('x'),
      ),
      throwsStateError,
    );
  });
}
