import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoio.dart';
import 'app_test.dart' show kixikila;

Map<String, dynamic> ordem() => {
  'kixikila': kixikila(estado: 'ordem_definida'),
  'fechada_em': '2026-11-20',
  'compromisso': '5b1e0c33${'0' * 48}77aa21f0',
  'segredo': 'c0ffee11${'0' * 48}deadbeef',
  'assinar_ate': '2026-11-27',
  'semente': '9f2c7a41${'0' * 48}08be41a3',
  'ordem_sorteio': ['Rui Quintas', 'Teresa Neto', 'Joana Tchikuteni'],
  'linhas': [
    {
      'posicao': 1,
      'recebe_em': '2026-12-28',
      'participante': 'Rui Quintas',
      'banco': 'BPC',
      'preferencias': [1],
      'escolha': 1,
      'mandato': 'aceite',
    },
    {
      'posicao': 2,
      'recebe_em': '2027-01-25',
      'participante': 'Teresa Neto',
      'banco': 'BAI',
      'preferencias': [1, 2],
      'escolha': 2,
      'mandato': 'aceite',
    },
    {
      'posicao': 3,
      'recebe_em': '2027-02-25',
      'participante': 'Joana Tchikuteni',
      'banco': 'BAI',
      'preferencias': [1, 3],
      'escolha': 2,
      'mandato': 'por_assinar',
    },
  ],
  'mandatos_aceites': 2,
  'bancos': {'BPC': 1, 'BAI': 2},
  'comissao_bancos_por_ciclo': 180000,
};

void main() {
  testWidgets('O02 → O04: ordem sorteada e reprodução do sorteio', (
    tester,
  ) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_operador',
      respostas: {
        '/admin/kixikilas': () =>
            json(200, [kixikila(estado: 'ordem_definida')]),
        '/admin/kixikilas/k-1/ordem': () => json(200, ordem()),
        '/admin/kixikilas/k-1/ordem/reproducao': () =>
            json(200, {'coincide': true, 'semente': 'x'}),
      },
    );
    await tester.pumpAndSettle();
    final ver = find.widgetWithText(TextButton, 'Ver ordem');
    await tester.ensureVisible(ver);
    await tester.pumpAndSettle();
    await tester.tap(ver);
    await tester.pumpAndSettle();

    expect(find.text('K-1053 · BPC · Secundário'), findsOneWidget);
    expect(find.text('2 de 3 mandatos aceites'), findsOneWidget);
    expect(find.text('28/12/2026'), findsOneWidget);
    expect(find.textContaining('(2.ª escolha)'), findsNWidgets(2));
    expect(find.text('Por assinar'), findsOneWidget);
    expect(find.text('9f2c7a41…08be41a3'), findsOneWidget);
    expect(find.text('5b1e0c33…77aa21f0'), findsOneWidget); // compromisso
    expect(find.text('c0ffee11…deadbeef'), findsOneWidget); // segredo revelado
    expect(find.text('Quintas, Neto, Tchikuteni'), findsOneWidget);
    expect(find.text('3 de 3 na 1.ª ou 2.ª escolha'), findsOneWidget);
    expect(find.text('BPC (criador)'), findsOneWidget);

    final reproduzir = find.text('Reproduzir sorteio');
    await tester.ensureVisible(reproduzir);
    await tester.pumpAndSettle();
    await tester.tap(reproduzir);
    await tester.pumpAndSettle();
    expect(
      servidor.pedidos.map((p) => p.$1),
      contains('/admin/kixikilas/k-1/ordem/reproducao'),
    );
    expect(find.textContaining('o resultado coincide'), findsOneWidget);
  });

  testWidgets('O02: mandatos fora do prazo, pode cancelar com ordem', (
    tester,
  ) async {
    await abrir(
      tester,
      papel: 'kixi_operador',
      respostas: {
        '/admin/kixikilas': () => json(200, [
          kixikila(estado: 'ordem_definida', precisaDecisao: true),
          kixikila(id: 'k-2', estado: 'ordem_definida'),
        ]),
      },
    );
    await tester.pumpAndSettle();
    expect(find.text('Por decidir'), findsOneWidget);
    expect(find.widgetWithText(TextButton, 'Cancelar'), findsOneWidget);
    expect(find.widgetWithText(TextButton, 'Ver ordem'), findsNWidgets(2));
  });

  testWidgets('O02: por decidir, adiar com novas datas (RF-ORD-04)', (
    tester,
  ) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_operador',
      respostas: {
        '/admin/kixikilas': () =>
            json(200, [kixikila(estado: 'publicada', precisaDecisao: true)]),
        '/admin/kixikilas/k-1/adiar': () =>
            json(200, kixikila(estado: 'publicada')),
      },
    );
    await tester.pumpAndSettle();
    expect(find.text('Por decidir'), findsOneWidget);
    final adiar = find.widgetWithText(TextButton, 'Adiar');
    await tester.ensureVisible(adiar);
    await tester.pumpAndSettle();
    await tester.tap(adiar);
    await tester.pumpAndSettle();

    final confirmar = find.widgetWithText(FilledButton, 'Adiar');
    // A nova data de início tem de ser depois da atual (05/01/2027).
    await tester.enterText(
      find.widgetWithText(TextField, 'Nova data de início'),
      '01012027',
    );
    await tester.enterText(
      find.widgetWithText(TextField, 'Candidaturas até'),
      '20122026',
    );
    await tester.pump();
    expect(tester.widget<FilledButton>(confirmar).onPressed, isNull);
    await tester.enterText(
      find.widgetWithText(TextField, 'Nova data de início'),
      '05022027',
    );
    await tester.pump();
    expect(
      tester.widget<FilledButton>(confirmar).onPressed,
      isNull,
    ); // falta o motivo
    await tester.enterText(
      find.widgetWithText(TextField, 'Motivo'),
      'Sem candidatos suficientes.',
    );
    await tester.pump();
    await tester.tap(confirmar);
    await tester.pumpAndSettle();

    final pedido = servidor.pedidos.firstWhere(
      (p) => p.$1 == '/admin/kixikilas/k-1/adiar',
    );
    expect(pedido.$2, {
      'data_inicio': '2027-02-05',
      'candidaturas_ate': '2026-12-20',
      'motivo': 'Sem candidatos suficientes.',
    });
    expect(find.text('K-1053 adiada para 05/02/2027.'), findsOneWidget);
  });
}
