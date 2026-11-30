import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoio.dart';

const _idLote = '3f2a9c1b-0000-4000-8000-000000000031';

Map<String, dynamic> lote({
  String estado = 'gerado',
  bool podeAprovar = true,
  String tipo = 'comissoes',
}) => {
  'id': _idLote,
  'banco_id': 'b-1',
  'banco': 'BAI',
  'tipo': tipo,
  'estado': estado,
  'data_valor': '2026-10-29',
  'total': 6480000,
  'registos': 2,
  'gerado_por': podeAprovar ? 'job:comissoes' : 'operador',
  'gerado_por_operador_id': podeAprovar ? null : 'o-1',
  'gerado_em': '2026-10-28T23:40:00Z',
  'por_aprovar': estado == 'gerado',
  'pode_aprovar': estado == 'gerado' && podeAprovar,
  'aprovado_por': null,
  'aprovado_em': null,
  'recusado_por': null,
  'recusado_em': null,
  'motivo_recusa': null,
  'enviado_em': null,
  'erro_envio': null,
};

Map<String, dynamic> instrucao(String ref, int valor, String banco) => {
  'id': 'i-$ref',
  'referencia': ref,
  'tipo': 'credito',
  'finalidade': 'comissao',
  'valor': valor,
  'destino': 'banco',
  'conta_mascarada': null,
  'banco_destino': banco,
  'referencia_kixikila': null,
  'ciclo_numero': null,
  'estado': 'pendente',
  'motivo_retorno': null,
  'retorno_em': null,
  'saldo_razao': valor,
  'confere': true,
};

Map<String, dynamic> loteDetalhe({
  String estado = 'gerado',
  bool podeAprovar = true,
  bool? extratoConfere,
}) => {
  'extrato': extratoConfere == null
      ? null
      : {
          'data': '2026-10-29',
          'saldo_final': 288900000,
          'saldo_razao': extratoConfere ? 288900000 : 287900000,
          'confere': extratoConfere,
        },
  'lote': lote(estado: estado, podeAprovar: podeAprovar),
  'instrucoes': [
    instrucao('COM202610BAI', 2340000, 'BAI'),
    {
      ...instrucao('PAG1039P2', 4140000, 'BAI'),
      'destino': 'participante',
      'conta_mascarada': '0040 •••• 8901',
      'referencia_kixikila': 'K-1039',
      'ciclo_numero': 3,
    },
  ],
  'razao': {
    'total_lote': 6480000,
    'instrucoes_que_conferem': 2,
    'instrucoes_que_nao_conferem': 0,
    'confere': true,
  },
};

Map<String, dynamic> excecao({
  String estado = 'aberta',
  String tipo = 'contribuicao_em_falta',
}) => {
  'id': 'ex-12',
  'tipo': tipo,
  'estado': estado,
  'banco_id': 'b-1',
  'banco': 'BIC',
  'ciclo_id': 'ci-3',
  'referencia_kixikila': 'K-1039',
  'ciclo_numero': 3,
  'contribuicao_id': 'co-1',
  'lote_id': null,
  'ficheiro_id': null,
  'detalhe': 'SALDO_INSUFICIENTE',
  'aberta_em': '2026-10-26T08:00:00Z',
  'escalada_em': null,
  'resolvida_em': estado == 'resolvida' ? '2026-10-27T10:00:00Z' : null,
  'resolucao_automatica': false,
};

Map<String, dynamic> excecaoDetalhe({
  String estado = 'aberta',
  String tipo = 'contribuicao_em_falta',
}) => {
  'excecao': excecao(estado: estado, tipo: tipo),
  'nota_resolucao': estado == 'resolvida'
      ? 'Crédito confirmado pelo BIC.'
      : null,
  'resolvida_por': null,
  'cronologia': [
    {
      'evento': 'aberta',
      'ator': 'job:retornos',
      'nota': null,
      'em': '2026-10-26T08:00:00Z',
    },
  ],
};

Map<String, dynamic> conta(String tipo, int saldo, {String? dono}) => {
  'codigo': dono == null ? tipo : '$tipo:$dono',
  'tipo': tipo,
  'dono': dono,
  'saldo': saldo,
  'natureza_certa': true,
};

Map<String, dynamic> balancete() => {
  'data': '2026-10-28',
  'contas': [
    conta('flg_custodia', 288900000),
    conta('operacional_kixi', 59330000),
    conta('kixikila_em_liquidacao', 0, dono: 'k-1'),
    conta('a_pagar_participante', -267300000, dono: 'u-1'),
    conta('comissao_a_pagar_banco', -2340000, dono: 'b-1'),
    conta('comissao_a_pagar_banco', -1620000, dono: 'b-2'),
    conta('iva_a_pagar', -7500000),
    conta('receita_comissoes', -56070000),
    conta('receita_taxa_anual', -13400000),
  ],
  'total': 0,
  'kixikilas_em_liquidacao': [
    {
      'kixikila_id': 'k-1',
      'referencia': 'K-1045',
      'estado': 'ativa',
      'saldo': 0,
    },
  ],
  'verificacoes': [
    {'codigo': 'soma_zero', 'ok': true, 'detalhe': '0'},
    {
      'codigo': 'transacoes_equilibradas',
      'ok': true,
      'detalhe': '0 desequilibradas',
    },
    {
      'codigo': 'flg_confere',
      'ok': true,
      'detalhe': 'extrato de 2026-10-28: banco 288900000, razão 288900000',
    },
  ],
  'equilibrado': true,
};

Future<void> tocar(WidgetTester tester, Finder alvo) async {
  await tester.ensureVisible(alvo);
  await tester.pumpAndSettle();
  await tester.tap(alvo);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('O01: o painel é a página inicial', (tester) async {
    await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/painel',
      respostas: {
        '/admin/painel': () => json(200, painelJson(lotes: 3, excecoes: 2)),
      },
    );
    expect(find.text('Painel de operações'), findsOneWidget);
    expect(find.text('Lotes por aprovar'), findsOneWidget);
    expect(find.text('194.400,00 Kz'), findsOneWidget);
    expect(find.text('21.600.000,00 Kz'), findsOneWidget);
    expect(find.text('Equilibrado'), findsOneWidget);
    expect(find.text('Contribuição em falta'), findsOneWidget);
    expect(find.text('2 exceções por resolver'), findsOneWidget);
  });

  testWidgets('O05: filtros por estado e tipo', (tester) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/lotes',
      respostas: {
        '/admin/lotes': () => json(200, [lote()]),
      },
    );
    List<Map<String, dynamic>> consultas() => [
      for (final p in servidor.pedidos)
        if (p.$1 == '/admin/lotes') p.$3,
    ];
    // Por omissão: os que estão por aprovar.
    expect(consultas().last, {'estado': 'gerado'});
    expect(find.text('Por aprovar · 1'), findsOneWidget);
    expect(find.text('L-3F2A9C1B'), findsOneWidget);
    expect(find.text('Comissões aos bancos'), findsWidgets);
    expect(find.text('64.800,00'), findsOneWidget);
    expect(find.widgetWithText(FilledButton, 'Rever'), findsOneWidget);

    await tester.tap(find.text('Enviados'));
    await tester.pumpAndSettle();
    expect(consultas().last, {'estado': 'enviado'});

    await tester.tap(find.text('Todos os tipos'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Pagamentos').last);
    await tester.pumpAndSettle();
    expect(consultas().last, {'estado': 'enviado', 'tipo': 'pagamentos'});

    await tester.tap(find.text('Todos'));
    await tester.pumpAndSettle();
    expect(consultas().last, {'tipo': 'pagamentos'});
  });

  testWidgets('O06: aprovar com TOTP envia o código e a Idempotency-Key', (
    tester,
  ) async {
    var aprovado = false;
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/lotes/$_idLote',
      respostas: {
        '/admin/lotes/$_idLote': () =>
            json(200, loteDetalhe(estado: aprovado ? 'aprovado' : 'gerado')),
        '/admin/lotes/$_idLote/aprovar': () {
          aprovado = true;
          return json(200, loteDetalhe(estado: 'aprovado'));
        },
      },
    );
    expect(find.text('Lote L-3F2A9C1B'), findsOneWidget);
    expect(find.text('0040 •••• 8901'), findsOneWidget); // conta mascarada
    expect(find.text('K-1039 · ciclo 3'), findsOneWidget);
    expect(find.textContaining('Bate com o razão'), findsOneWidget);

    await tocar(tester, find.widgetWithText(FilledButton, 'Aprovar e enviar'));
    final confirmar = find.descendant(
      of: find.byType(AlertDialog),
      matching: find.widgetWithText(FilledButton, 'Aprovar e enviar'),
    );
    expect(tester.widget<FilledButton>(confirmar).onPressed, isNull);
    await tester.enterText(
      find.widgetWithText(TextField, 'Código da aplicação autenticadora'),
      '508217',
    );
    await tester.pump();
    await tester.tap(confirmar);
    await tester.pumpAndSettle();

    final pedido = servidor.pedidos.singleWhere(
      (p) => p.$1 == '/admin/lotes/$_idLote/aprovar',
    );
    expect(pedido.$2, {'codigo_totp': '508217'});
    expect(pedido.$4['Idempotency-Key'], matches(RegExp(r'^[0-9a-f]{32}$')));
    expect(
      find.text('L-3F2A9C1B aprovado. Segue para o gateway.'),
      findsOneWidget,
    );
    expect(find.text('Aprovado'), findsOneWidget);
  });

  testWidgets('O06: o 403 quatro_olhos e o código errado mostram o texto', (
    tester,
  ) async {
    var tentativa = 0;
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/lotes/$_idLote',
      respostas: {
        '/admin/lotes/$_idLote': () => json(200, loteDetalhe()),
        '/admin/lotes/$_idLote/aprovar': () => ++tentativa == 1
            ? json(400, {'code': 'codigo_invalido', 'status': 400})
            : json(403, {'code': 'quatro_olhos', 'status': 403}),
      },
    );
    await tocar(tester, find.widgetWithText(FilledButton, 'Aprovar e enviar'));
    final campo = find.widgetWithText(
      TextField,
      'Código da aplicação autenticadora',
    );
    final confirmar = find.descendant(
      of: find.byType(AlertDialog),
      matching: find.widgetWithText(FilledButton, 'Aprovar e enviar'),
    );
    await tester.enterText(campo, '111111');
    await tester.pump();
    await tester.tap(confirmar);
    await tester.pumpAndSettle();
    expect(find.textContaining('está errado ou já foi usado'), findsOneWidget);

    await tester.enterText(campo, '222222');
    await tester.pump();
    await tester.tap(confirmar);
    await tester.pumpAndSettle();
    expect(
      find.textContaining('não o pode aprovar (quatro olhos)'),
      findsOneWidget,
    );
    expect(find.byType(AlertDialog), findsOneWidget); // continua aberto

    // A mesma ação repetida leva a mesma chave (RNF-11).
    final chaves = {
      for (final p in servidor.pedidos)
        if (p.$1.endsWith('/aprovar')) p.$4['Idempotency-Key'],
    };
    expect(chaves, hasLength(1));
  });

  testWidgets('O06: pode_aprovar falso desativa "Aprovar" e diz porquê', (
    tester,
  ) async {
    await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/lotes/$_idLote',
      respostas: {
        '/admin/lotes/$_idLote': () =>
            json(200, loteDetalhe(podeAprovar: false)),
      },
    );
    final aprovar = find.widgetWithText(FilledButton, 'Aprovar e enviar');
    await tester.ensureVisible(aprovar);
    expect(tester.widget<FilledButton>(aprovar).onPressed, isNull);
    expect(find.textContaining('tem de ser outro Financeiro'), findsOneWidget);
  });

  testWidgets('O06: recusar exige o motivo', (tester) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/lotes/$_idLote',
      respostas: {
        '/admin/lotes/$_idLote': () => json(200, loteDetalhe()),
        '/admin/lotes/$_idLote/recusar': () =>
            json(200, loteDetalhe(estado: 'recusado')),
      },
    );
    await tocar(tester, find.widgetWithText(OutlinedButton, 'Recusar'));
    final recusar = find.widgetWithText(FilledButton, 'Recusar lote');
    expect(tester.widget<FilledButton>(recusar).onPressed, isNull);
    await tester.enterText(
      find.widgetWithText(TextField, 'Motivo da recusa'),
      'Valor do BAI não confere com o contrato.',
    );
    await tester.pump();
    await tester.tap(recusar);
    await tester.pumpAndSettle();
    final pedido = servidor.pedidos.singleWhere(
      (p) => p.$1 == '/admin/lotes/$_idLote/recusar',
    );
    expect(pedido.$2, {'motivo': 'Valor do BAI não confere com o contrato.'});
    expect(pedido.$4['Idempotency-Key'], isA<String>());
  });

  testWidgets('O07: resolver exige a nota e diz que não lança dinheiro', (
    tester,
  ) async {
    var resolvida = false;
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/excecoes',
      respostas: {
        '/admin/excecoes': () =>
            json(200, [excecao(estado: resolvida ? 'resolvida' : 'aberta')]),
        '/admin/excecoes/ex-12': () => json(
          200,
          excecaoDetalhe(estado: resolvida ? 'resolvida' : 'aberta'),
        ),
        '/admin/excecoes/ex-12/resolver': () {
          resolvida = true;
          return json(200, excecaoDetalhe(estado: 'resolvida'));
        },
      },
    );
    expect(servidor.pedidos.firstWhere((p) => p.$1 == '/admin/excecoes').$3, {
      'estado': 'por_resolver',
    });
    await tocar(tester, find.text('K-1039 · ciclo 3'));
    expect(find.text('Aberta automaticamente'), findsNothing);
    expect(find.textContaining('Aberta automaticamente'), findsOneWidget);
    // O mockup bloqueava o participante: aqui não há nada disso.
    expect(find.textContaining('bloqueado'), findsNothing);
    expect(find.widgetWithText(OutlinedButton, 'Escalar'), findsOneWidget);

    await tocar(
      tester,
      find.widgetWithText(FilledButton, 'Resolver sem lançar dinheiro'),
    );
    expect(find.textContaining('Não lança dinheiro'), findsOneWidget);
    final confirmar = find.descendant(
      of: find.byType(AlertDialog),
      matching: find.widgetWithText(
        FilledButton,
        'Resolver sem lançar dinheiro',
      ),
    );
    expect(tester.widget<FilledButton>(confirmar).onPressed, isNull);
    await tester.enterText(find.widgetWithText(TextField, 'Nota'), 'ok');
    await tester.pump();
    expect(tester.widget<FilledButton>(confirmar).onPressed, isNull); // < 3
    await tester.enterText(
      find.widgetWithText(TextField, 'Nota'),
      'Crédito confirmado pelo BIC.',
    );
    await tester.pump();
    await tester.tap(confirmar);
    await tester.pumpAndSettle();
    final pedido = servidor.pedidos.singleWhere(
      (p) => p.$1 == '/admin/excecoes/ex-12/resolver',
    );
    expect(pedido.$2, {'nota': 'Crédito confirmado pelo BIC.'});
    expect(pedido.$4['Idempotency-Key'], isA<String>());
    expect(
      find.text('Exceção resolvida. Nenhum movimento foi lançado.'),
      findsOneWidget,
    );
  });

  testWidgets('O08: contas com o IVA, total a zero e verificações', (
    tester,
  ) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/razao',
      respostas: {'/admin/razao/balancete': () => json(200, balancete())},
    );
    expect(find.text('Balancete'), findsOneWidget);
    expect(find.text('IVA a pagar'), findsOneWidget);
    expect(find.text('75.000,00'), findsOneWidget);
    expect(find.text('Comissão a pagar ao banco (2)'), findsOneWidget);
    expect(find.text('39.600,00'), findsOneWidget);
    expect(find.text('Total'), findsOneWidget);
    expect(find.text('Soma dos saldos: 0,00 Kz'), findsOneWidget);
    expect(find.text('3.482.300,00'), findsNWidgets(2)); // devedor = credor
    expect(find.textContaining('(a ligar)'), findsNothing);
    expect(
      find.text(
        'FLG reconciliado: razão 2.889.000,00 Kz = extrato do banco de custódia.',
      ),
      findsOneWidget,
    );
    expect(find.text('Confere com o último extrato.'), findsOneWidget);
    expect(find.textContaining('BPC'), findsNothing);
    expect(find.text('K-1045'), findsOneWidget);
    expect(
      servidor.pedidos.firstWhere((p) => p.$1 == '/admin/razao/balancete').$3,
      isEmpty, // hoje
    );
  });

  testWidgets('O06: extrato do banco de custódia a conferir', (tester) async {
    await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/lotes/$_idLote',
      respostas: {
        '/admin/lotes/$_idLote': () =>
            json(200, loteDetalhe(extratoConfere: true)),
      },
    );
    final cartao = find.text('Extrato do banco de custódia');
    await tester.ensureVisible(cartao);
    expect(cartao, findsOneWidget);
    expect(find.text('29/10/2026'), findsOneWidget);
    expect(find.text('2.889.000,00 Kz'), findsNWidgets(2));
    expect(find.text('Sim'), findsOneWidget);
    expect(find.textContaining('só se aprova'), findsNothing);
  });

  testWidgets('O06: extrato sem conferir avisa e o 409 flg_nao_confere explica', (
    tester,
  ) async {
    await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/lotes/$_idLote',
      respostas: {
        '/admin/lotes/$_idLote': () =>
            json(200, loteDetalhe(extratoConfere: false)),
        '/admin/lotes/$_idLote/aprovar': () => json(409, {
          'code': 'flg_nao_confere',
          'status': 409,
          'data': '2026-10-29',
          'saldo_final': 288900000,
          'saldo_razao': 287900000,
        }),
      },
    );
    await tester.ensureVisible(find.text('Extrato do banco de custódia'));
    expect(find.text('Não'), findsOneWidget);
    expect(find.text('2.879.000,00 Kz'), findsOneWidget);
    expect(
      find.textContaining('O extrato não confere com o razão'),
      findsOneWidget,
    );
    await tocar(tester, find.widgetWithText(FilledButton, 'Aprovar e enviar'));
    await tester.enterText(
      find.widgetWithText(TextField, 'Código da aplicação autenticadora'),
      '508217',
    );
    await tester.pump();
    await tester.tap(
      find.descendant(
        of: find.byType(AlertDialog),
        matching: find.widgetWithText(FilledButton, 'Aprovar e enviar'),
      ),
    );
    await tester.pumpAndSettle();
    expect(
      find.text(
        'O extrato do banco de custódia de 29/10/2026 não confere com o razão: '
        'extrato 2.889.000,00 Kz, razão 2.879.000,00 Kz. Não se aprovam saídas '
        'até a diferença ser explicada.',
      ),
      findsOneWidget,
    );
  });

  testWidgets('O06: sem extrato num lote de comissões, aviso', (tester) async {
    await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/lotes/$_idLote',
      respostas: {'/admin/lotes/$_idLote': () => json(200, loteDetalhe())},
    );
    await tester.ensureVisible(find.text('Extrato do banco de custódia'));
    expect(
      find.text('Ainda não há extrato da conta FLG para este lote.'),
      findsOneWidget,
    );
    expect(find.textContaining('Falta o extrato'), findsOneWidget);
  });

  testWidgets('O07: envio_incerto exige a decisão e envia-a', (tester) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/excecoes',
      respostas: {
        '/admin/excecoes': () => json(200, [excecao(tipo: 'envio_incerto')]),
        '/admin/excecoes/ex-12': () =>
            json(200, excecaoDetalhe(tipo: 'envio_incerto')),
        '/admin/excecoes/ex-12/resolver': () => json(
          200,
          excecaoDetalhe(estado: 'resolvida', tipo: 'envio_incerto'),
        ),
      },
    );
    await tocar(tester, find.text('K-1039 · ciclo 3'));
    expect(find.text('Envio incerto'), findsWidgets);
    await tocar(
      tester,
      find.widgetWithText(FilledButton, 'Resolver sem lançar dinheiro'),
    );
    final confirmar = find.descendant(
      of: find.byType(AlertDialog),
      matching: find.widgetWithText(
        FilledButton,
        'Resolver sem lançar dinheiro',
      ),
    );
    await tester.enterText(
      find.widgetWithText(TextField, 'Nota'),
      'O BAI confirmou por telefone que não recebeu.',
    );
    await tester.pump();
    // Sem a decisão não se resolve.
    expect(tester.widget<FilledButton>(confirmar).onPressed, isNull);
    await tester.tap(
      find.text(
        'O banco não recebeu o ficheiro (gera um lote novo, por aprovar)',
      ),
    );
    await tester.pump();
    await tester.tap(confirmar);
    await tester.pumpAndSettle();
    final pedido = servidor.pedidos.singleWhere(
      (p) => p.$1 == '/admin/excecoes/ex-12/resolver',
    );
    expect(pedido.$2, {
      'nota': 'O BAI confirmou por telefone que não recebeu.',
      'decisao': 'nao_chegou',
    });
  });

  testWidgets('O07: escalar envia a Idempotency-Key e reutiliza-a', (
    tester,
  ) async {
    var tentativa = 0;
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/excecoes',
      respostas: {
        '/admin/excecoes': () => json(200, [excecao()]),
        '/admin/excecoes/ex-12': () => json(200, excecaoDetalhe()),
        '/admin/excecoes/ex-12/escalar': () => ++tentativa == 1
            ? json(503, {'code': 'indisponivel', 'status': 503})
            : json(200, excecaoDetalhe(estado: 'escalada')),
      },
    );
    await tocar(tester, find.text('K-1039 · ciclo 3'));
    for (var i = 0; i < 2; i++) {
      await tocar(tester, find.widgetWithText(OutlinedButton, 'Escalar'));
      await tester.enterText(
        find.widgetWithText(TextField, 'Nota'),
        'Retorno do BIC em atraso.',
      );
      await tester.pump();
      await tester.tap(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.widgetWithText(FilledButton, 'Escalar'),
        ),
      );
      await tester.pumpAndSettle();
      if (i == 0) {
        // Falhou: o diálogo mostra o erro; fecha-se e repete-se a ação.
        await tester.tap(find.text('Cancelar'));
        await tester.pumpAndSettle();
      }
    }
    final pedidos = [
      for (final p in servidor.pedidos)
        if (p.$1 == '/admin/excecoes/ex-12/escalar') p,
    ];
    expect(pedidos, hasLength(2));
    expect(pedidos.first.$2, {'nota': 'Retorno do BIC em atraso.'});
    expect(
      pedidos.first.$4['Idempotency-Key'],
      matches(RegExp(r'^[0-9a-f]{32}$')),
    );
    expect(
      pedidos.last.$4['Idempotency-Key'],
      pedidos.first.$4['Idempotency-Key'],
    );
    expect(find.text('Exceção escalada.'), findsOneWidget);
  });

  testWidgets('O01: o balancete mostra o FLG e a hora do último job', (
    tester,
  ) async {
    await abrir(
      tester,
      papel: 'kixi_financeiro',
      em: '/painel',
      respostas: {
        '/admin/painel': () =>
            json(200, painelJson()..['balancete']['flg_confere'] = false),
      },
    );
    expect(
      find.textContaining('FLG não confere com o extrato'),
      findsOneWidget,
    );
    expect(find.textContaining('última verificação'), findsOneWidget);
  });
}
