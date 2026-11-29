import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'tema_test.dart' show contraste;

void main() {
  // Regra 11: o logótipo vem sempre de docs/identidade/logos, sem alterações.
  for (final variante in KixiLogoVariante.values) {
    test('${variante.ficheiro} é igual ao de docs/identidade/logos', () {
      final copia = File('assets/logos/${variante.ficheiro}').readAsBytesSync();
      final original = File(
        '../../../docs/identidade/logos/${variante.ficheiro}',
      ).readAsBytesSync();
      expect(copia, original);
    });
  }

  testWidgets('o logótipo é anunciado como "Kixi Capital"', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: KixiLogo()));
    expect(find.bySemanticsLabel('Kixi Capital'), findsOneWidget);
  });

  test('texto branco e menta legíveis sobre o fundo de marca (RNF-17)', () {
    for (final cor in KixiGradientes.hero.colors) {
      expect(contraste(Colors.white, cor), greaterThanOrEqualTo(4.5));
      expect(contraste(KixiCores.menta400, cor), greaterThanOrEqualTo(3.0));
    }
  });

  test('caixa de aviso legível (RNF-17)', () {
    expect(
      contraste(KixiCores.aviso, KixiCores.avisoClaro),
      greaterThanOrEqualTo(4.5),
    );
  });
}
