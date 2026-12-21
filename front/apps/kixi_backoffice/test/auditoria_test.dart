import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoio.dart';

/// Uma linha de GET /admin/auditoria (O09, RF-BKO-06).
Map<String, dynamic> linhaJson(
  String id, {
  String acao = 'decidir_validacao',
  String ator = 'banco_analista:7f3e0000-0000-0000-0000-000000000000',
  Map<String, dynamic> quem = const {
    'tipo': 'operador',
    'papel': 'banco_analista',
    'nome': 'Carlos Mendes',
    'banco': 'BAI',
    'ativo': true,
  },
}) => {
  'id': id,
  'em': '2026-10-29T08:52:31Z',
  'ator': ator,
  'quem': quem,
  'acao': acao,
  'entidade': 'validacao_bancaria',
  'entidade_id': '7f3e1c2a-0000-0000-0000-000000000000',
  'antes': {'estado': 'pendente', 'salario_validado': null},
  'depois': {'estado': 'aprovada', 'salario_validado': 85000000},
  'ip': '10.24.8.113',
  'id_correlacao': 'req-5c1d9a',
};

void main() {
  testWidgets('O09: lista, painel com a alteração e "Carregar mais"', (
    tester,
  ) async {
    final servidor = ServidorFalso();
    servidor.respostas['/admin/auditoria'] = () =>
        servidor.pedidos.last.$3['cursor'] == null
        ? json(200, {
            'de': '2026-10-22T00:00:00Z',
            'ate': '2026-10-29T00:00:00Z',
            'itens': [linhaJson('a-1')],
            'proximo_cursor': 'c-2',
          })
        : json(200, {
            'de': '2026-10-22T00:00:00Z',
            'ate': '2026-10-29T00:00:00Z',
            'itens': [
              linhaJson(
                'a-2',
                acao: 'gerar_lote',
                ator: 'job:clkc',
                quem: const {'tipo': 'sistema'},
              ),
            ],
            'proximo_cursor': null,
          });
    await abrir(
      tester,
      papel: 'kixi_compliance',
      em: '/auditoria',
      servidor: servidor,
    );

    expect(find.text('Carlos Mendes · BAI'), findsOneWidget);
    expect(find.text('decidir validacao'), findsOneWidget);
    final primeiro = servidor.pedidos.lastWhere(
      (p) => p.$1 == '/admin/auditoria',
    );
    expect(primeiro.$3.keys, containsAll(['de', 'ate', 'limite']));

    await tester.tap(find.text('decidir validacao'));
    await tester.pumpAndSettle();
    expect(find.textContaining('"pendente"'), findsOneWidget);
    expect(find.textContaining('85000000'), findsOneWidget);
    expect(find.text('10.24.8.113'), findsOneWidget);

    await tester.tap(find.text('Carregar mais'));
    await tester.pumpAndSettle();
    expect(find.text('gerar lote'), findsOneWidget);
    expect(find.text('kixi-worker'), findsOneWidget);
    expect(find.text('Carregar mais'), findsNothing);
    final segundo = servidor.pedidos.lastWhere(
      (p) => p.$1 == '/admin/auditoria',
    );
    expect(segundo.$3['cursor'], 'c-2');
    expect(segundo.$3['de'], primeiro.$3['de']); // o mesmo intervalo
  });

  testWidgets('O09: os filtros vão para a API', (tester) async {
    final servidor = ServidorFalso();
    servidor.respostas['/admin/auditoria'] = () => json(200, {
      'de': '2026-10-22T00:00:00Z',
      'ate': '2026-10-29T00:00:00Z',
      'itens': <Object>[],
      'proximo_cursor': null,
    });
    await abrir(
      tester,
      papel: 'kixi_compliance',
      em: '/auditoria',
      servidor: servidor,
    );
    expect(find.text('Sem registos com estes filtros.'), findsOneWidget);

    await tester.tap(find.text('Últimos 30 dias'));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextField, 'Entidade'), 'lote');
    await tester.tap(find.text('Filtrar'));
    await tester.pumpAndSettle();
    final pedido = servidor.pedidos.lastWhere(
      (p) => p.$1 == '/admin/auditoria',
    );
    expect(pedido.$3['entidade'], 'lote');
    final de = DateTime.parse(pedido.$3['de'] as String);
    final ate = DateTime.parse(pedido.$3['ate'] as String);
    expect(ate.difference(de).inDays, 30);
  });

  testWidgets('O09: só o Compliance vê a auditoria', (tester) async {
    await abrir(tester, papel: 'kixi_operador', em: '/auditoria');
    expect(
      find.text(
        'Registo só de acrescento de todas as ações · '
        'retenção de 10 anos',
      ),
      findsNothing,
    );
  });
}
