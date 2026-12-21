import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_backoffice/features/painel/painel_pagina.dart';
import 'package:kixi_backoffice/router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'apoio.dart';

/// Os rótulos do menu lateral (NavigationRail).
List<String> menu(WidgetTester tester) => [
  for (final d
      in tester
          .widget<NavigationRail>(find.byType(NavigationRail))
          .destinations)
    (d.label as Text).data!,
];

void main() {
  testWidgets('O01: receitas sem IVA, IVA à parte e o gráfico de 6 meses', (
    tester,
  ) async {
    await abrir(tester, papel: 'kixi_financeiro', em: '/painel');
    expect(find.text('Cabeças pagas por mês'), findsOneWidget);
    final grafico = tester.widget<KixiGraficoBarras>(
      find.byType(KixiGraficoBarras),
    );
    expect(grafico.barras.map((b) => b.rotulo), [
      'Mai',
      'Jun',
      'Jul',
      'Ago',
      'Set',
      'Out',
    ]);
    expect(find.text('21,6'), findsOneWidget);
    expect(find.text('2,0'), findsOneWidget);
    expect(find.text('0,0'), findsOneWidget);

    expect(find.text('Receitas de outubro (sem IVA)'), findsOneWidget);
    expect(find.text('132.631,58 Kz'), findsOneWidget); // comissões
    expect(find.text('115.789,47 Kz'), findsOneWidget); // taxas anuais
    expect(find.text('248.421,05 Kz'), findsOneWidget); // total
    expect(find.text('vs. mês anterior: 87.192,98 Kz'), findsNWidgets(2));
    expect(find.textContaining('IVA à parte'), findsOneWidget);
    expect(find.textContaining('total 34.778,95 Kz'), findsOneWidget);
    expect(find.textContaining(RegExp('rendimento|desempenho')), findsNothing);
  });

  test('milhões de Kz com uma casa, meio para cima', () {
    expect(milhoesDeKz(2160000000), '21,6');
    expect(milhoesDeKz(5000000), '0,1'); // 50.000,00 Kz
    expect(milhoesDeKz(4999999), '0,0');
  });

  testWidgets('menu do Operador: Painel, Kixikilas, Relatórios, Parâmetros e '
      'Operadores e bancos', (tester) async {
    await abrir(tester, papel: 'kixi_operador', em: '/painel');
    expect(menu(tester), [
      'Painel',
      'Kixikilas',
      'Relatórios',
      'Parâmetros',
      'Operadores e bancos',
    ]);
    // Sem acesso aos lotes: o atalho do painel não navega.
    final router = routerDe(tester);
    router.go('/lotes');
    await tester.pumpAndSettle();
    expect(find.text('Painel de operações'), findsOneWidget);
  });

  testWidgets(
    'menu do Financeiro: Painel, Lotes, Exceções, Razão e Relatórios',
    (tester) async {
      await abrir(tester, papel: 'kixi_financeiro', em: '/painel');
      expect(menu(tester), [
        'Painel',
        'Lotes',
        'Exceções',
        'Razão',
        'Relatórios',
      ]);
      routerDe(tester).go('/kixikilas/nova');
      await tester.pumpAndSettle();
      expect(find.text('Painel de operações'), findsOneWidget);
    },
  );

  testWidgets(
    'menu do Compliance: Painel, Razão, Auditoria e Operadores e bancos',
    (tester) async {
      await abrir(tester, papel: 'kixi_compliance', em: '/painel');
      expect(menu(tester), [
        'Painel',
        'Razão',
        'Auditoria',
        'Operadores e bancos',
      ]);
      routerDe(tester).go('/excecoes');
      await tester.pumpAndSettle();
      expect(find.text('Painel de operações'), findsOneWidget);
    },
  );

  test('redirecionar: fora do papel volta ao painel', () {
    AsyncData<Utilizador?> de(Papel p) =>
        AsyncData(Utilizador(id: 'o', papel: p));
    expect(
      redirecionar(de(Papel.kixiOperador), Uri.parse('/lotes/x')),
      '/painel',
    );
    expect(
      redirecionar(de(Papel.kixiOperador), Uri.parse('/kixikilas/nova')),
      isNull,
    );
    expect(
      redirecionar(de(Papel.kixiFinanceiro), Uri.parse('/lotes/x')),
      isNull,
    );
    expect(
      redirecionar(de(Papel.kixiFinanceiro), Uri.parse('/parametros')),
      '/painel',
    );
    expect(redirecionar(de(Papel.kixiCompliance), Uri.parse('/razao')), isNull);
    expect(
      redirecionar(de(Papel.kixiCompliance), Uri.parse('/kixikilas')),
      '/painel',
    );
  });
}
