import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoio.dart';

Future<void> irParaOrdens(WidgetTester tester) async {
  await tester.tap(find.text('Ordens').last);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('12: em curso, histórico com o motivo e desistência', (
    tester,
  ) async {
    final (servidor, _) = await abrirApp(
      tester,
      papelComSessao: 'participante',
    );
    servidor.respostas['/me/participacoes'] = (_) => json(200, [
      candidaturaJson(),
      candidaturaJson(
        id: 'c-2',
        estado: 'rejeitada',
        motivo: 'Contacte o seu gestor de conta.',
      ),
    ]);
    servidor.respostas['/candidaturas/c-1'] = (_) => json(204, null);
    await irParaOrdens(tester);

    expect(find.text('Em curso · 1'), findsOneWidget);
    expect(find.text('Resposta do BAI até'), findsOneWidget);
    expect(find.text('03/11/2026'), findsOneWidget);

    await tester.tap(find.text('Histórico · 1'));
    await tester.pumpAndSettle();
    expect(
      find.text('Motivo: Contacte o seu gestor de conta.'),
      findsOneWidget,
    );

    await tester.tap(find.text('Em curso · 1'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Desistir da candidatura'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Desistir'));
    await tester.pumpAndSettle();
    expect(servidor.pedidos.map((p) => p.$1), contains('/candidaturas/c-1'));
  });

  testWidgets('12 → 14 → 13: sorteada, assina o mandato e vê o calendário', (
    tester,
  ) async {
    final (servidor, _) = await abrirApp(
      tester,
      papelComSessao: 'participante',
    );
    servidor.respostas['/me/participacoes'] = (_) => json(200, [
      candidaturaJson(
        estado: 'aprovada',
        posicao: 3,
        kixikilaEstado: 'ordem_definida',
      ),
    ]);
    var assinado = false;
    servidor.respostas['/candidaturas/c-1/mandato/codigo'] = (_) =>
        json(200, {'desafio_id': 'd-m', 'reenviar_em_segundos': 60});
    servidor.respostas['/candidaturas/c-1/mandato'] = (dados) {
      if (dados.isNotEmpty) assinado = true;
      return json(
        200,
        mandatoJson(aceiteEm: assinado ? '2026-11-30T10:00:00Z' : null),
      );
    };
    await irParaOrdens(tester);
    expect(find.text('3 de 6'), findsOneWidget);
    expect(find.text('Desistir da candidatura'), findsNothing); // TC-20
    await tester.tap(find.text('Assinar mandato'));
    await tester.pumpAndSettle();

    // Ecrã 14, com os valores do mockup.
    expect(
      find.textContaining('posição 3 (a tua 2.ª escolha)'),
      findsOneWidget,
    );
    expect(find.text('BAI 0040 •••• 8901'), findsOneWidget);
    expect(
      find.text('Depois do salário (dia 23) · dez 2026 a mai 2027'),
      findsOneWidget,
    );
    expect(find.text('6 · 600.000,00 Kz'), findsOneWidget);
    expect(find.text('594.000,00 Kz'), findsOneWidget);
    final assinar = find.widgetWithText(FilledButton, 'Assinar mandato');
    expect(tester.widget<FilledButton>(assinar).onPressed, isNull);
    // Abaixo da dobra, num ecrã de telemóvel.
    await tester.scrollUntilVisible(
      find.byType(CheckboxListTile),
      200,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('Assina até 07/12/2026.'), findsOneWidget);
    await tester.tap(find.byType(CheckboxListTile));
    await tester.pump();
    // Confirmação reforçada: pede o código SMS e assina com ele.
    await tester.tap(assinar);
    await tester.pumpAndSettle();
    expect(find.textContaining('código por SMS'), findsOneWidget);
    await tester.enterText(find.byType(TextField), '482713');
    await tester.pumpAndSettle();

    expect(
      servidor.pedidos
          .firstWhere(
            (p) => p.$1 == '/candidaturas/c-1/mandato' && p.$2.isNotEmpty,
          )
          .$2,
      {
        'aceito': true,
        'versao_texto': '1.1',
        'desafio_id': 'd-m',
        'codigo': '482713',
      },
    );
    // Ecrã 13: o próprio mês e só as posições dos outros.
    expect(find.text('K-1045 · calendário'), findsOneWidget);
    expect(find.text('Fevereiro 2027 · tu'), findsOneWidget);
    expect(find.textContaining('posição 1'), findsOneWidget);
    await tester.scrollUntilVisible(
      find.textContaining('Mandato de débito ativo'),
      200,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.textContaining('0040 •••• 8901'), findsOneWidget);
  });
}
