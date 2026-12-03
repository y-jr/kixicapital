import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_core/kixi_core.dart';

import 'apoio.dart';

Map<String, dynamic> kixikila({
  String id = 'k-1',
  String estado = 'rascunho',
  String criadaPor = 'o-2',
  bool precisaDecisao = false,
}) => {
  'id': id,
  'referencia': 'K-1053',
  'banco_criador_id': 'b-1',
  'banco_criador': 'BPC',
  'nivel': 'secundario',
  'contribuicao_mensal': 20000000,
  'participantes': 6,
  'candidaturas': 0,
  'data_inicio': '2027-01-05',
  'candidaturas_ate': '2026-12-20',
  'dia_salario': 23,
  'estado': estado,
  'criada_por': criadaPor,
  'publicada_por': null,
  'criado_em': '2026-11-29T10:00:00Z',
  'motivo_cancelamento': null,
  'precisa_decisao': precisaDecisao,
};

void main() {
  testWidgets('sem sessão pede a entrada com TOTP', (tester) async {
    await abrir(tester);
    expect(find.text('Backoffice'), findsOneWidget);
    expect(find.text('Código da aplicação autenticadora'), findsOneWidget);
  });

  testWidgets('operador do banco não entra no Backoffice', (tester) async {
    final (servidor, sessao) = await abrir(tester);
    servidor.respostas['/auth/operador/login'] = () => json(200, {
      'access_token': tokenDe('banco_analista'),
      'refresh_token': 'r',
    });
    servidor.respostas['/auth/sair'] = () => json(204, null);
    await preencher(tester, '391702');
    await tester.tap(find.widgetWithText(FilledButton, 'Entrar'));
    await tester.pumpAndSettle();
    expect(
      find.text('Esta conta não tem acesso ao Backoffice.'),
      findsOneWidget,
    );
    expect(await sessao.tokenRefresh(), isNull);
  });

  testWidgets('O02: quatro olhos no botão de publicar', (tester) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_operador',
      respostas: {
        '/admin/kixikilas': () => json(200, [
          kixikila(),
          kixikila(id: 'k-2', criadaPor: 'o-1'), // criada por mim
        ]),
        '/admin/kixikilas/k-1/publicar': () =>
            json(200, kixikila(estado: 'publicada')),
      },
    );
    await tester.pumpAndSettle();
    final publicar = find.widgetWithText(TextButton, 'Publicar');
    expect(publicar, findsNWidgets(2));
    final botoes = tester.widgetList<TextButton>(publicar).toList();
    expect(botoes[0].onPressed, isNotNull);
    expect(botoes[1].onPressed, isNull); // eu criei: outro tem de publicar
    await tester.ensureVisible(publicar.first);
    await tester.pumpAndSettle();
    await tester.tap(publicar.first);
    await tester.pumpAndSettle();
    expect(
      servidor.pedidos.map((p) => p.$1),
      contains('/admin/kixikilas/k-1/publicar'),
    );
    expect(find.text('K-1053 publicada.'), findsOneWidget);
  });

  testWidgets('O02: cancelar pede o motivo', (tester) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_operador',
      respostas: {
        '/admin/kixikilas': () => json(200, [kixikila(estado: 'publicada')]),
        '/admin/kixikilas/k-1/cancelar': () =>
            json(200, kixikila(estado: 'cancelada')),
      },
    );
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.widgetWithText(TextButton, 'Cancelar'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(TextButton, 'Cancelar'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextField, 'Motivo'),
      'Sem procura.',
    );
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, 'Cancelar kixikila'));
    await tester.pumpAndSettle();
    final pedido = servidor.pedidos.firstWhere(
      (p) => p.$1 == '/admin/kixikilas/k-1/cancelar',
    );
    expect(pedido.$2, {'motivo': 'Sem procura.'});
  });

  testWidgets('O03: pré-visualização dos parâmetros e rascunho em cêntimos', (
    tester,
  ) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'kixi_operador',
      respostas: {
        '/admin/kixikilas/simulacao': () => json(200, {
          'cabeca': 60000000,
          'comissao': 600000,
          'parte_kixi': 420000,
          'parte_bancos': 180000,
          'liquido_beneficiario': 59400000,
          'iva': 51579,
          'receita_kixi': 368421,
        }),
        '/admin/kixikilas': () => json(201, kixikila()),
      },
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Nova kixikila'));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Banco criador'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('BPC — Banco de Poupança e Crédito').last);
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextField, 'Contribuição mensal'),
      '100.000,00',
    );
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(find.text('594.000,00 Kz'), findsOneWidget);
    expect(find.text('4.200,00 Kz'), findsOneWidget);
    // A parte da Kixi inclui o IVA: a decomposição vem da API.
    expect(find.text('Kixi (IVA incluído)'), findsOneWidget);
    expect(find.text('515,79 Kz'), findsOneWidget);
    expect(find.text('3.684,21 Kz'), findsOneWidget);
    // O dia de liquidação já não se escolhe (regra 6.2).
    expect(find.text('Dia de liquidação (D0)'), findsNothing);
    expect(
      find.textContaining('dia de salários do banco criador'),
      findsOneWidget,
    );

    await tester.enterText(
      find.widgetWithText(TextField, 'Data de início'),
      '05012027',
    );
    await tester.enterText(
      find.widgetWithText(TextField, 'Candidaturas até'),
      '20122026',
    );
    await tester.pump();
    await tester.ensureVisible(find.text('Guardar rascunho'));
    await tester.tap(find.text('Guardar rascunho'));
    await tester.pumpAndSettle();

    final criar = servidor.pedidos.lastWhere(
      (p) => p.$1 == '/admin/kixikilas' && p.$2 != null,
    );
    final corpo = criar.$2! as Map<String, dynamic>;
    expect(corpo['contribuicao_mensal'], 10000000);
    expect(corpo['participantes'], 6);
    expect(corpo.containsKey('dia_liquidacao'), isFalse);
    expect(corpo['banco_criador_id'], 'b-1');
    expect(corpo['data_inicio'], '2027-01-05');
    expect(corpo['candidaturas_ate'], '2026-12-20');
  });

  testWidgets('O03: 422 contribuicao_fora_da_faixa mostra a faixa do nível', (
    tester,
  ) async {
    var aCriar = false;
    await abrir(
      tester,
      papel: 'kixi_operador',
      respostas: {
        '/admin/kixikilas/simulacao': () => json(422, {'code': 'x'}),
        '/admin/kixikilas': () => aCriar
            ? json(422, {
                'code': 'contribuicao_fora_da_faixa',
                'status': 422,
                'detail': 'Fora da faixa.',
                'minimo': 1000000,
                'maximo': 15000000,
              })
            : json(200, []),
      },
    );
    await tester.tap(find.text('Nova kixikila'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Banco criador'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('BPC — Banco de Poupança e Crédito').last);
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextField, 'Contribuição mensal'),
      '200.000,00',
    );
    await tester.enterText(
      find.widgetWithText(TextField, 'Data de início'),
      '05012027',
    );
    await tester.enterText(
      find.widgetWithText(TextField, 'Candidaturas até'),
      '20122026',
    );
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    aCriar = true;
    await tester.ensureVisible(find.text('Guardar rascunho'));
    await tester.tap(find.text('Guardar rascunho'));
    await tester.pumpAndSettle();
    expect(
      find.text('Fora da faixa do terciário: de 10.000,00 Kz a 150.000,00 Kz.'),
      findsOneWidget,
    );
  });

  testWidgets('web: a sessão volta pelo cookie e sair chama /auth/sair', (
    tester,
  ) async {
    final (servidor, sessao) = await abrir(
      tester,
      papel: 'kixi_operador',
      web: true,
      respostas: {
        '/auth/refresh': () =>
            json(200, {'access_token': tokenDe('kixi_operador')}),
        '/auth/sair': () => json(204, null),
      },
    );
    // Sem nada guardado no browser: a sessão veio do cookie HttpOnly.
    final refresh = servidor.pedidos.first;
    expect(refresh.$1, '/auth/refresh');
    expect(refresh.$2, isNull);
    expect(refresh.$4[ContratoSessaoWeb.cabecalhoCliente], 'web');
    expect(await sessao.tokenRefresh(), isNull);
    expect(find.text('E-mail institucional'), findsNothing);

    await tester.tap(find.byTooltip('Terminar sessão'));
    await tester.pumpAndSettle();
    final sair = servidor.pedidos.last;
    expect(sair.$1, '/auth/sair');
    expect(sair.$2, isNull);
    expect(sair.$4[ContratoSessaoWeb.cabecalhoCliente], 'web');
    expect(find.text('E-mail institucional'), findsOneWidget);
  });
}
