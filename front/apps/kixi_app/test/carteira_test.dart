import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoio.dart';

Map<String, dynamic> notificacao(
  String id,
  String titulo, {
  bool lida = false,
  String categoria = 'debito',
}) => {
  'id': id,
  'evento': 'aviso_debito',
  'categoria': categoria,
  'titulo': titulo,
  'detalhe': 'K-1041 · 25/11/2026 · conta BAI •••• 8901',
  'criado_em': DateTime.now().toUtc().toIso8601String(),
  'lida': lida,
  'kixikila_id': null,
  'participacao_id': null,
};

/// O ponto verde das não lidas.
final porLer = find.byWidgetPredicate(
  (w) => w is Icon && w.semanticLabel == 'Por ler',
);

Future<void> irPara(WidgetTester tester, String separador) async {
  await tester.tap(find.text(separador).last);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('11: carteira com os valores do mockup e os filtros', (
    tester,
  ) async {
    final (servidor, _) = await abrirApp(
      tester,
      papelComSessao: 'participante',
    );
    servidor.respostas['/me/movimentos'] = (_) {
      final query = servidor.consultas.last.$3;
      return json(
        200,
        movimentosJson(tipo: query['tipo'] as String? ?? 'todos'),
      );
    };
    await irPara(tester, 'Carteira');
    expect(find.text('150.000,00 Kz'), findsOneWidget); // comprometido
    expect(find.text('100.000,00 Kz'), findsOneWidget); // reservado
    expect(find.text('950.000,00'), findsOneWidget);
    expect(find.text('495.000,00'), findsOneWidget);
    // O próximo débito usa a data do D−5 que vem da API.
    expect(find.text('DÉBITO · 18/11'), findsOneWidget);
    expect(find.text('A RECEBER · 25/11'), findsOneWidget);
    expect(find.text('891.000,00'), findsOneWidget);
    expect(find.text('CAPACIDADE DISPONÍVEL POR MÊS'), findsOneWidget);
    expect(find.text('5.000,00 Kz'), findsOneWidget);
    // Sem o extrato PDF (RF-CAR-04 é C).
    expect(find.textContaining('PDF'), findsNothing);

    final movimentos = find.text('Recebimento K-0987');
    await tester.scrollUntilVisible(
      movimentos,
      200,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('Contribuição K-1041 (BAI)'), findsOneWidget);
    expect(find.text('26/10/2026 · ciclo 3 de 6'), findsOneWidget);
    expect(find.text('−150.000,00 Kz'), findsOneWidget);
    expect(
      find.text('25/06/2026 · comissão 5.000,00 descontada'),
      findsOneWidget,
    );
    expect(find.text('+495.000,00 Kz'), findsOneWidget);
    expect(find.textContaining('Distribuição'), findsNothing);

    await tocarVisivel(tester, find.widgetWithText(ChoiceChip, 'Recebimentos'));
    expect(servidor.consultas.last.$2, '/me/movimentos');
    expect(servidor.consultas.last.$3, {'tipo': 'recebimentos'});
    expect(find.text('Contribuição K-1041 (BAI)'), findsNothing);
    expect(find.text('Recebimento K-0987'), findsOneWidget);

    await tocarVisivel(tester, find.widgetWithText(ChoiceChip, 'Taxa anual'));
    expect(servidor.consultas.last.$3, {'tipo': 'taxas'});
    expect(find.text('Taxa anual 2026'), findsOneWidget);
    expect(find.text('−1.000,00 Kz'), findsOneWidget);
  });

  testWidgets('20: na web, os KPIs e os próximos movimentos', (tester) async {
    await abrirApp(tester, papelComSessao: 'participante');
    tester.view.physicalSize = const Size(1440, 1000);
    await tester.pumpAndSettle();
    await irPara(tester, 'Carteira');
    expect(
      find.text('Compromissos, recebimentos e movimentos consolidados.'),
      findsOneWidget,
    );
    expect(find.text('Histórico financeiro'), findsOneWidget);
    expect(find.text('Próximos movimentos'), findsOneWidget);
    expect(find.text('21/12 · débito 100.000,00 Kz'), findsOneWidget);
    expect(find.text('K-1045 · se o mandato for assinado'), findsOneWidget);
    for (final f in ['Todos', 'Contribuições', 'Recebimentos', 'Taxa anual']) {
      expect(find.widgetWithText(ChoiceChip, f), findsOneWidget);
    }
  });

  testWidgets('RF-FAT-02: comprovativos da taxa anual', (tester) async {
    final (servidor, _) = await abrirApp(
      tester,
      papelComSessao: 'participante',
    );
    servidor.respostas['/me/taxas'] = (_) => json(200, [
      {
        'id': 't-1',
        'ano': 2026,
        'valor': 100000,
        'base': 87719,
        'iva': 12281,
        'estado': 'paga',
        'vence_em': '2026-05-05',
        'paga_em': '2026-05-05T09:00:00Z',
        'referencia': 'TAX2026U1',
        'conta_mascarada': '0040 •••• 8901',
        'tentativas': 1,
      },
    ]);
    await irPara(tester, 'Carteira');
    final ligacao = find.text('Comprovativos dos débitos');
    await tocarVisivel(tester, ligacao);
    expect(find.text('Comprovativo · taxa anual 2026'), findsOneWidget);
    expect(find.text('877,19 Kz'), findsOneWidget);
    expect(find.text('122,81 Kz'), findsOneWidget);
    expect(find.text('1.000,00 Kz'), findsOneWidget);
    expect(find.text('Paga'), findsOneWidget);
    expect(find.text('TAX2026U1'), findsOneWidget);
    expect(find.text('0040 •••• 8901'), findsOneWidget);
    expect(find.textContaining(RegExp('[Ff]atura')), findsNothing);
  });

  testWidgets('15: o sino, marcar como lida e marcar todas', (tester) async {
    var naoLidas = 2;
    final (servidor, _) = await abrirApp(
      tester,
      papelComSessao: 'participante',
      preparar: (s) =>
          s.respostas['/me/notificacoes/nao-lidas'] = (_) =>
              json(200, {'nao_lidas': naoLidas}),
    );
    servidor.respostas['/me/notificacoes'] = (_) => json(200, {
      'itens': [
        notificacao('n-1', 'Débito de 150.000,00 Kz em 3 dias'),
        notificacao(
          'n-2',
          'Sorteio feito: posição 3 na K-1045',
          categoria: 'mandato',
        ),
        notificacao(
          'n-3',
          'Conta validada pelo BAI',
          lida: true,
          categoria: 'validacao',
        ),
      ],
      'proximo_cursor': null,
      'nao_lidas': 2,
    });
    servidor.respostas['/me/notificacoes/n-1/lida'] = (_) {
      naoLidas = 1;
      return json(204, null);
    };
    servidor.respostas['/me/notificacoes/lidas'] = (_) {
      naoLidas = 0;
      return json(200, {'marcadas': 1});
    };
    await irPara(tester, 'Carteira');
    expect(find.byTooltip('Notificações, 2 por ler'), findsOneWidget);
    await tester.tap(find.byTooltip('Notificações, 2 por ler'));
    await tester.pumpAndSettle();

    expect(find.text('HOJE'), findsOneWidget);
    expect(find.text('Débito de 150.000,00 Kz em 3 dias'), findsOneWidget);
    expect(porLer, findsNWidgets(2));

    await tester.tap(find.text('Débito de 150.000,00 Kz em 3 dias'));
    await tester.pumpAndSettle();
    expect(
      servidor.consultas.map((c) => (c.$1, c.$2)),
      contains(('POST', '/me/notificacoes/n-1/lida')),
    );
    expect(porLer, findsOneWidget);

    await tester.tap(find.text('Marcar lidas'));
    await tester.pumpAndSettle();
    expect(
      servidor.consultas.map((c) => (c.$1, c.$2)),
      contains(('POST', '/me/notificacoes/lidas')),
    );
    expect(porLer, findsNothing);
    final marcar = find.widgetWithText(TextButton, 'Marcar lidas');
    expect(tester.widget<TextButton>(marcar).onPressed, isNull);

    await tester.tap(find.byType(BackButton));
    await tester.pumpAndSettle();
    expect(find.byTooltip('Notificações'), findsOneWidget); // sem badge
  });

  testWidgets('16: preferências com PUT e os obrigatórios sem interruptor', (
    tester,
  ) async {
    final (servidor, _) = await abrirApp(
      tester,
      papelComSessao: 'participante',
    );
    servidor.respostas['/me/notificacoes/preferencias'] = (dados) => json(
      200,
      dados.isEmpty
          ? preferenciasJson()
          : preferenciasJson(
              sms: dados['sms_debitos_recebimentos'] as bool,
              novas: dados['novas_kixikilas'] as bool,
            ),
    );
    await irPara(tester, 'Perfil');
    final novas = find.widgetWithText(
      SwitchListTile,
      'Alertas de novas kixikilas',
    );
    await tester.ensureVisible(novas);
    await tester.pumpAndSettle();
    // Só dois interruptores; a novas kixikilas é opt-in (desligada).
    expect(find.byType(SwitchListTile), findsNWidgets(2));
    expect(tester.widget<SwitchListTile>(novas).value, isFalse);
    expect(
      find.textContaining('Os avisos obrigatórios não se desligam'),
      findsOneWidget,
    );
    expect(find.textContaining('aviso prévio de débito'), findsWidgets);
    expect(find.textContaining('por e-mail e na app'), findsOneWidget);
    // Sem biometria (RF-AUT-07 é C) nem "Alterar palavra-passe" (sem RF).
    expect(find.textContaining('biométrico'), findsNothing);
    expect(find.text('Alterar palavra-passe'), findsNothing);

    await tocarVisivel(tester, novas);
    final put = servidor.consultas.lastWhere(
      (c) => c.$2 == '/me/notificacoes/preferencias',
    );
    expect(put.$1, 'PUT');
    expect(
      servidor.pedidos
          .lastWhere((p) => p.$1 == '/me/notificacoes/preferencias')
          .$2,
      {'sms_debitos_recebimentos': true, 'novas_kixikilas': true},
    );
    expect(tester.widget<SwitchListTile>(novas).value, isTrue);
  });

  testWidgets('taxa anual em atraso: motivo no mercado e erro na candidatura', (
    tester,
  ) async {
    final (servidor, _) = await abrirApp(
      tester,
      papelComSessao: 'participante',
      // Antes de abrir: o mercado fica em cache ao trocar de separador.
      preparar: (s) =>
          s.respostas['/kixikilas'] = (_) =>
              json(200, mercadoJson([kixikilaJson()])),
    );
    servidor.respostas['/kixikilas/k-1'] = (_) => json(200, kixikilaJson());
    servidor.respostas['/kixikilas/k-1/candidaturas'] = (_) =>
        json(403, {'code': 'taxa_anual_em_atraso', 'status': 403});
    await irPara(tester, 'Carteira');
    await irPara(tester, 'Mercado');
    await tester.tap(find.text('BPC'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Candidatar-me'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Dezembro 2026'));
    await tester.pump();
    await tester.tap(find.text('Submeter candidatura'));
    await tester.pumpAndSettle();
    expect(
      find.text(
        'Tens a taxa anual por pagar: não podes fazer novas candidaturas até ela '
        'ser cobrada.',
      ),
      findsOneWidget,
    );
  });

  testWidgets('mercado: o motivo de bloqueio da taxa anual', (tester) async {
    await abrirApp(
      tester,
      papelComSessao: 'participante',
      // Antes de abrir: o mercado fica em cache ao trocar de separador.
      preparar: (s) => s.respostas['/kixikilas'] = (_) => json(
        200,
        mercadoJson([
          kixikilaJson(compativel: false, motivo: 'taxa_anual_em_atraso'),
        ]),
      ),
    );
    await irPara(tester, 'Carteira');
    await irPara(tester, 'Mercado');
    await tester.tap(find.textContaining('Todas'));
    await tester.pumpAndSettle();
    expect(find.text('Taxa anual por pagar'), findsWidgets);
  });
}
