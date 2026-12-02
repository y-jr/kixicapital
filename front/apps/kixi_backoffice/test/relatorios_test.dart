import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/misc.dart' show Override;
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_backoffice/features/relatorios/relatorios_pagina.dart';
import 'package:kixi_core/kixi_core.dart';

import 'apoio.dart';

/// GET /admin/relatorios/{tipo} no contrato assumido (RF-BKO-05).
Map<String, dynamic> relatorioJson(String tipo) => {
  'tipo': tipo,
  'colunas': [
    {'chave': 'banco', 'titulo': 'Banco', 'tipo': 'texto'},
    {'chave': 'ciclos', 'titulo': 'Ciclos', 'tipo': 'inteiro'},
    {'chave': 'comissao', 'titulo': 'Comissão (Kz)', 'tipo': 'centimos'},
    {'chave': 'ultimo', 'titulo': 'Último D0', 'tipo': 'data'},
  ],
  'linhas': [
    {
      'banco': 'BAI',
      'ciclos': 1250,
      'comissao': 150000000,
      'ultimo': '2026-11-25',
    },
    {'banco': 'BPC', 'ciclos': 3, 'comissao': 180000, 'ultimo': null},
  ],
  'gerado_em': '2026-11-30T10:20:00Z',
};

ResponseBody csv(String texto) => ResponseBody.fromBytes(
  utf8.encode(texto),
  200,
  headers: {
    'content-type': ['text/csv; charset=utf-8'],
  },
);

/// Um servidor com os relatórios: JSON ou CSV conforme o `?formato=`.
ServidorFalso servidorComRelatorios() {
  final servidor = ServidorFalso();
  for (final t in TipoRelatorio.values) {
    servidor.respostas['/admin/relatorios/${t.caminho}'] = () =>
        servidor.pedidos.last.$3['formato'] == 'csv'
        ? csv('banco;comissao\nBAI;150000000\n')
        : json(200, relatorioJson(t.caminho));
  }
  return servidor;
}

void main() {
  late ServidorFalso servidor;

  Future<void> abrirRelatorios(
    WidgetTester tester, {
    String papel = 'kixi_financeiro',
    List<Override> overrides = const [],
  }) async {
    (servidor, _) = await abrir(
      tester,
      papel: papel,
      em: '/relatorios',
      servidor: servidorComRelatorios(),
      overrides: overrides,
    );
  }

  testWidgets('RF-BKO-05: tabela com Kz, datas e inteiros pt-AO', (
    tester,
  ) async {
    await abrirRelatorios(tester);
    expect(find.text('Comissão (Kz)'), findsOneWidget);
    expect(find.text('1.500.000,00 Kz'), findsOneWidget);
    expect(find.text('1.800,00 Kz'), findsOneWidget);
    expect(find.text('1.250'), findsOneWidget);
    expect(find.text('25/11/2026'), findsOneWidget);
    expect(find.text('—'), findsOneWidget); // data em falta
    expect(
      find.textContaining('2 linhas · gerado em 30/11/2026'),
      findsOneWidget,
    );
    expect(find.textContaining(RegExp('rendimento|desempenho')), findsNothing);

    // Por omissão: o volume, do dia 1 do mês até hoje, todos os bancos.
    final pedido = servidor.pedidos.lastWhere(
      (p) => p.$1.startsWith('/admin/relatorios/'),
    );
    expect(pedido.$1, '/admin/relatorios/volume');
    final hoje = DateUtils.dateOnly(DateTime.now());
    String iso(DateTime d) => d.toIso8601String().substring(0, 10);
    expect(pedido.$3, {
      'de': iso(DateTime(hoje.year, hoje.month)),
      'ate': iso(hoje),
    });
  });

  testWidgets('mudar de relatório e de banco pede com os filtros', (
    tester,
  ) async {
    await abrirRelatorios(tester);
    await tester.tap(find.text('Comissão por banco'));
    await tester.pumpAndSettle();
    expect(servidor.pedidos.last.$1, '/admin/relatorios/comissao-banco');

    await tester.tap(find.text('Todos os bancos'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Banco de Poupança e Crédito').last);
    await tester.pumpAndSettle();
    expect(servidor.pedidos.last.$1, '/admin/relatorios/comissao-banco');
    expect(servidor.pedidos.last.$3['banco'], 'b-1');
  });

  testWidgets('descarregar CSV: o ficheiro da API, com nome e filtros', (
    tester,
  ) async {
    final guardados = <(String, Uint8List)>[];
    await abrirRelatorios(
      tester,
      papel: 'kixi_operador',
      overrides: [
        guardarFicheiroProvider.overrideWithValue((
          nome,
          bytes, {
          tipo = '',
        }) async {
          guardados.add((nome, bytes));
        }),
      ],
    );

    await tester.tap(find.text('Kixikilas ativas'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Descarregar CSV'));
    await tester.pumpAndSettle();

    final pedido = servidor.pedidos.last;
    expect(pedido.$1, '/admin/relatorios/kixikilas-ativas');
    expect(pedido.$3['formato'], 'csv');
    expect(pedido.$3['de'], isNotNull);
    final (nome, bytes) = guardados.single;
    expect(nome, startsWith('kixi-kixikilas-ativas_'));
    expect(nome, endsWith('.csv'));
    expect(utf8.decode(bytes), 'banco;comissao\nBAI;150000000\n');
  });

  testWidgets('erro da API: a mensagem do código, sem o detalhe técnico', (
    tester,
  ) async {
    await abrir(
      tester,
      papel: 'kixi_operador',
      em: '/relatorios',
      respostas: {
        '/admin/relatorios/volume': () => json(422, {
          'code': 'dados_invalidos',
          'title': 'Dados inválidos',
          'status': 422,
        }),
      },
    );
    expect(find.text('Há campos por corrigir.'), findsOneWidget);
  });

  testWidgets('só Operador e Financeiro abrem os relatórios', (tester) async {
    await abrir(tester, papel: 'kixi_compliance', em: '/relatorios');
    expect(find.text('Painel de operações'), findsOneWidget);
    expect(find.text('Descarregar CSV'), findsNothing);
  });

  test('células: valores inesperados mostram-se como texto', () {
    const kz = ColunaRelatorio(
      chave: 'v',
      titulo: 'V',
      tipo: TipoColuna.centimos,
    );
    const data = ColunaRelatorio(
      chave: 'd',
      titulo: 'D',
      tipo: TipoColuna.data,
    );
    expect(formatarCelula(kz, 150000000), '1.500.000,00 Kz');
    expect(formatarCelula(kz, null), '—');
    expect(formatarCelula(kz, '12'), '12');
    expect(formatarCelula(data, '2026-11-05'), '05/11/2026');
    expect(formatarCelula(data, 'nov'), 'nov');
  });
}
