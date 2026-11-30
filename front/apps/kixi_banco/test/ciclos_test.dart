import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoio.dart';

Map<String, dynamic> linhaCiclo({
  String id = 'ci-1',
  String estado = 'fechado',
  int emFalta = 1,
  int excecoes = 1,
}) => {
  'ciclo_id': id,
  'kixikila_id': 'k-1',
  'referencia': 'K-1039',
  'numero': 1,
  'data_instrucao': '2026-08-18',
  'data_liquidacao': '2026-08-25',
  'estado': estado,
  'clientes': 2,
  'valor': 30000000,
  'creditadas': 2 - emFalta,
  'em_falta': emFalta,
  'excecoes_abertas': excecoes,
};

Map<String, dynamic> ciclos() => {
  'kpis': {
    'proximo_d5': '2026-11-18',
    'proximo_d0': '2026-11-25',
    'comissao_mes': 2340000,
    'falhas_ultimos_ciclos': 1,
    'ciclos_considerados': 6,
  },
  'ciclos': [
    linhaCiclo(id: 'ci-2', estado: 'agendado', emFalta: 0, excecoes: 0)
      ..['numero'] = 4
      ..['data_liquidacao'] = '2026-11-25',
    linhaCiclo(),
  ],
};

Map<String, dynamic> contribuicao({
  String nome = 'Domingos Tati',
  String? id = 'co-1',
  String estado = 'falha',
  List<Map<String, dynamic>> excecoes = const [],
}) => {
  'participacao_id': 'p-$nome',
  'contribuicao_id': id,
  'cliente': nome,
  'referencia': 'C1039001P2',
  'valor': 15000000,
  'estado': estado,
  'retorno': {
    'estado': estado == 'falha' ? 'recusada' : 'executada',
    'motivo': estado == 'falha' ? 'SALDO_INSUFICIENTE' : null,
    'em': '2026-08-24T17:41:00Z',
  },
  'excecoes': excecoes,
};

Map<String, dynamic> cicloDetalhe({bool reportado = false}) => {
  'ciclo': linhaCiclo(),
  'contribuicoes': [
    contribuicao(
      excecoes: [
        {'id': 'ex-7', 'tipo': 'contribuicao_em_falta', 'estado': 'aberta'},
        if (reportado)
          {'id': 'ex-8', 'tipo': 'incumprimento_reportado', 'estado': 'aberta'},
      ],
    ),
    contribuicao(nome: 'Lucas Mbala', id: 'co-2', estado: 'creditada'),
  ],
};

Map<String, dynamic> excecaoDetalhe() => {
  'excecao': {
    'id': 'ex-8',
    'tipo': 'incumprimento_reportado',
    'estado': 'aberta',
    'banco_id': 'b-1',
    'banco': 'BAI',
    'ciclo_id': 'ci-1',
    'referencia_kixikila': 'K-1039',
    'ciclo_numero': 1,
    'contribuicao_id': 'co-1',
    'lote_id': null,
    'ficheiro_id': null,
    'detalhe': 'reportado_pelo_banco',
    'aberta_em': '2026-08-26T09:00:00Z',
    'escalada_em': null,
    'resolvida_em': null,
    'resolucao_automatica': false,
  },
  'nota_resolucao': null,
  'resolvida_por': null,
  'cronologia': <Object>[],
};

Future<void> tocar(WidgetTester tester, Finder alvo) async {
  await tester.ensureVisible(alvo);
  await tester.pumpAndSettle();
  await tester.tap(alvo);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('B07: KPIs e ciclos; abre o B08', (tester) async {
    await abrir(
      tester,
      papel: 'banco_analista',
      em: '/ciclos',
      respostas: {
        '/banco/ciclos': () => json(200, ciclos()),
        '/banco/ciclos/ci-1': () => json(200, cicloDetalhe()),
      },
    );
    expect(find.text('18/11/2026'), findsOneWidget);
    expect(find.text('25/11/2026'), findsOneWidget);
    expect(find.text('23.400,00 Kz'), findsOneWidget);
    expect(find.text('Falha nos últimos 6 ciclos'), findsOneWidget);
    expect(find.text('K-1039 · ciclo 1'), findsOneWidget);
    expect(find.text('K-1039 · ciclo 4'), findsOneWidget);
    expect(find.text('300.000,00'), findsNWidgets(2));
    expect(find.text('1/2'), findsOneWidget); // fechado: 1 de 2 creditadas
    expect(find.text('—'), findsOneWidget); // agendado: ainda sem retorno
    expect(find.text('Fechado'), findsOneWidget);
    expect(find.text('Agendado'), findsOneWidget);

    await tocar(tester, find.byTooltip('Abrir K-1039 · ciclo 1'));
    expect(find.text('K-1039 · ciclo 1 · D0 25/08'), findsOneWidget);
    expect(find.text('Domingos Tati'), findsOneWidget);
  });

  testWidgets('B08: só os dados da API e, para o analista, sem reportar', (
    tester,
  ) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'banco_analista',
      em: '/ciclos/ci-1',
      respostas: {'/banco/ciclos/ci-1': () => json(200, cicloDetalhe())},
    );
    expect(servidor.pedidos.map((p) => p.$1), contains('/banco/ciclos/ci-1'));
    expect(find.text('Domingos Tati'), findsOneWidget);
    expect(find.text('Lucas Mbala'), findsOneWidget);
    expect(find.text('C1039001P2'), findsNWidgets(2));
    expect(find.text('150.000,00'), findsNWidgets(2));
    expect(find.text('recusado · SALDO_INSUFICIENTE'), findsOneWidget);
    expect(find.text('executado'), findsOneWidget);
    expect(find.text('Falha'), findsOneWidget);
    expect(find.text('Creditada'), findsOneWidget);
    expect(
      find.textContaining('1 contribuição não foi creditada'),
      findsOneWidget,
    );
    expect(
      find.text('2 instruções · 1 creditada · 1 falha · 300.000,00 Kz'),
      findsOneWidget,
    );
    // Só as linhas que a API devolveu: nada de outros clientes nem de contas.
    expect(find.textContaining('••••'), findsNothing);
    expect(find.text('Reportar incumprimento'), findsNothing);
    expect(find.textContaining('Só o supervisor'), findsOneWidget);
  });

  testWidgets('B08: o supervisor reporta o incumprimento com confirmação', (
    tester,
  ) async {
    var reportado = false;
    final (servidor, _) = await abrir(
      tester,
      papel: 'banco_supervisor',
      em: '/ciclos/ci-1',
      respostas: {
        '/banco/ciclos/ci-1': () =>
            json(200, cicloDetalhe(reportado: reportado)),
        '/banco/ciclos': () => json(200, ciclos()),
        '/banco/contribuicoes/co-1/incumprimento': () {
          reportado = true;
          return json(200, excecaoDetalhe());
        },
      },
    );
    final botoes = find.widgetWithText(
      OutlinedButton,
      'Reportar incumprimento',
    );
    expect(botoes, findsNWidgets(2));

    // Cancelar não envia nada.
    await tocar(tester, botoes.first);
    expect(find.textContaining('Domingos Tati não pagou'), findsOneWidget);
    await tester.tap(find.text('Cancelar'));
    await tester.pumpAndSettle();
    expect(
      servidor.pedidos.where((p) => p.$1.endsWith('/incumprimento')),
      isEmpty,
    );

    await tocar(tester, botoes.first);
    await tester.tap(find.text('Confirmar incumprimento'));
    await tester.pumpAndSettle();
    final pedido = servidor.pedidos.singleWhere(
      (p) => p.$1 == '/banco/contribuicoes/co-1/incumprimento',
    );
    expect(pedido.$4['Idempotency-Key'], isA<String>());
    expect(
      find.text('Incumprimento de Domingos Tati reportado.'),
      findsOneWidget,
    );
    // Recarregado: já reportado, sem o botão nessa linha.
    expect(find.text('Incumprimento reportado'), findsOneWidget);
    expect(botoes, findsOneWidget);
  });

  testWidgets('B08: repetir depois de falhar reutiliza a Idempotency-Key', (
    tester,
  ) async {
    var tentativas = 0;
    final (servidor, _) = await abrir(
      tester,
      papel: 'banco_supervisor',
      em: '/ciclos/ci-1',
      respostas: {
        '/banco/ciclos/ci-1': () => json(200, cicloDetalhe()),
        '/banco/ciclos': () => json(200, ciclos()),
        '/banco/contribuicoes/co-1/incumprimento': () => ++tentativas == 1
            ? json(503, {'code': 'indisponivel', 'status': 503})
            : json(200, excecaoDetalhe()),
      },
    );
    final botao = find
        .widgetWithText(OutlinedButton, 'Reportar incumprimento')
        .first;
    for (var i = 0; i < 2; i++) {
      await tocar(tester, botao);
      await tester.tap(find.text('Confirmar incumprimento'));
      await tester.pumpAndSettle();
    }
    final chaves = [
      for (final p in servidor.pedidos)
        if (p.$1.endsWith('/incumprimento')) p.$4['Idempotency-Key'],
    ];
    expect(chaves, hasLength(2));
    expect(chaves.first, chaves.last);
  });

  testWidgets('B02: contribuições do mês e próximo ciclo', (tester) async {
    await abrir(
      tester,
      papel: 'banco_supervisor',
      em: '/painel',
      respostas: {
        '/banco/painel': () => json(200, {
          'validacoes_pendentes': 0,
          'candidaturas_pendentes': 0,
          'clientes_ativos': 41,
          'prazos': <Object>[],
          'contribuicoes_mes': {
            'total': 41,
            'creditadas': 40,
            'em_falta': 1,
            'valor': 615000000,
          },
          'proximo_ciclo': {
            'ciclo_id': 'ci-2',
            'kixikila_id': 'k-1',
            'referencia': 'K-1045',
            'numero': 2,
            'data_instrucao': '2026-11-18',
            'data_liquidacao': '2026-11-25',
            'estado': 'agendado',
            'contribuicoes': 43,
            'valor': 645000000,
          },
        }),
      },
    );
    expect(find.text('40/41'), findsOneWidget);
    expect(find.text('1 em falta'), findsOneWidget);
    expect(find.text('Próximo ciclo · novembro'), findsOneWidget);
    expect(find.text('18/11 · D−5 · lote de cobrança'), findsOneWidget);
    expect(
      find.text('43 débitos · 6.450.000,00 Kz a transferir para o FLG'),
      findsOneWidget,
    );
    expect(find.text('25/11 · D0 · pagamento das cabeças'), findsOneWidget);
  });
}
