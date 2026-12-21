import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoio.dart';

/// GET /admin/parametros (O10, RF-BKO-03). `autor`: quem propôs a v2.
Map<String, dynamic> estadoParametrosJson({String autor = 'o-2'}) {
  Map<String, dynamic> financeiros(int versao, {int taxa = 100000}) => {
    'comissao_sobre_cabeca': '0.01',
    'parte_kixi_da_comissao': '0.70',
    'max_participantes': 6,
    'min_participantes': 2,
    'taxa_anual': taxa,
    'prazo_resposta_banco_dias_uteis': 2,
    'dias_antes_instrucao': 5,
    'candidaturas_por_hora': 20,
    'limite_por_nivel': {
      'terciario': '0.30',
      'secundario': '0.40',
      'primario': '0.50',
    },
    'faixas_contribuicao': {
      'terciario': [1000000, 10000000],
      'secundario': [10000100, 50000000],
      'primario': [50000100, 200000000],
    },
    'salario_minimo_por_nivel': <String, int>{},
    'iva_taxa': '0.14',
    'iva_sobre_parte_bancos': false,
    'dias_uteis_apos_salario': 2,
  };
  Map<String, dynamic> versao(
    String chave,
    int v,
    Map<String, dynamic> valores,
  ) => {
    'id': v == 1 ? null : 'p-$v',
    'chave': chave,
    'versao': v,
    'vigente_desde': v == 1 ? null : '2026-12-01',
    'valores': valores,
    'justificacao': v == 1 ? '' : 'Alinhar com o inquérito financeiro.',
    'proposto_por': v == 1 ? null : {'id': autor, 'nome': 'Pedro Lopes'},
    'aprovado_por': null,
  };
  return {
    'campos': {
      'financeiros': financeiros(1).keys.toList(),
      'liquidacao': ['cobranca_max_por_lote', 'cobranca_max_diaria_por_banco'],
    },
    'em_vigor': {
      'financeiros': versao('financeiros', 1, financeiros(1)),
      'liquidacao': versao('liquidacao', 1, {
        'cobranca_max_por_lote': 50000000000,
        'cobranca_max_diaria_por_banco': 200000000000,
      }),
    },
    'agendadas': <Object>[],
    'propostas': [
      {
        'versao': versao('financeiros', 2, financeiros(2, taxa: 50000)),
        'criado_em': '2026-10-28T16:05:00Z',
        'alteracoes': [
          {'campo': 'taxa_anual', 'atual': 100000, 'proposto': 50000},
        ],
      },
    ],
  };
}

Map<String, dynamic> operadorJson(
  String id,
  String nome, {
  String papel = 'kixi_financeiro',
  String estado = 'ativo',
  String? banco,
}) => {
  'id': id,
  'nome': nome,
  'email': '${nome.split(' ').first.toLowerCase()}@exemplo.ao',
  'papel': papel,
  'banco_id': banco == null ? null : 'b-1',
  'banco': banco,
  'estado': estado,
  'bloqueado_ate': null,
  'convite_expira_em': estado == 'convidado' ? '2026-10-30T10:00:00Z' : null,
};

final bancosJson = [
  {
    'id': 'b-1',
    'codigo': 'BPC',
    'nome': 'Banco de Poupança e Crédito',
    'dia_processamento_salarios': 25,
    'custodia_flg': true,
    'ativo': true,
  },
];

Map<String, dynamic> propostaJson({String autor = 'o-2'}) => {
  'id': 'pa-1',
  'tipo': 'desativar_operador',
  'alvo_id': 'o-3',
  'alvo': 'Carla Dias',
  'dados': <String, Object>{},
  'motivo': 'Saiu da empresa.',
  'estado': 'pendente',
  'proposto_por': {'id': autor, 'nome': 'Pedro Lopes'},
  'decidido_por': null,
  'decidido_em': null,
  'nota_decisao': null,
  'criado_em': '2026-10-28T16:05:00Z',
  'exige_compliance': false,
};

/// Criar uma conta da Kixi: aprova-a o Compliance (revisão A2).
Map<String, dynamic> propostaContaKixiJson() => {
  ...propostaJson(),
  'id': 'pa-2',
  'tipo': 'criar_operador',
  'alvo_id': null,
  'alvo': 'Gil Neto',
  'dados': {
    'nome_operador': 'Gil Neto',
    'email': 'gil@kixicapital.ao',
    'papel': 'kixi_financeiro',
    'banco_id': null,
  },
  'motivo': 'Reforço da equipa financeira.',
  'exige_compliance': true,
};

void main() {
  testWidgets(
    'O10: valores em vigor, o que a proposta muda e aprovar com TOTP',
    (tester) async {
      final servidor = ServidorFalso();
      servidor.respostas['/admin/parametros'] = () =>
          json(200, estadoParametrosJson());
      servidor.respostas['/admin/parametros/p-2/aprovar'] = () =>
          json(204, null);
      await abrir(
        tester,
        papel: 'kixi_operador',
        em: '/parametros',
        servidor: servidor,
      );

      expect(find.text('Comissão sobre a cabeça'), findsOneWidget);
      expect(find.text('70%'), findsOneWidget);
      expect(
        find.text('Terciário 30%\nSecundário 40%\nPrimário 50%'),
        findsOneWidget,
      );
      expect(find.text('Proposta v2 · Financeiros e limites'), findsOneWidget);
      expect(find.text('500,00 Kz'), findsOneWidget);
      expect(find.text('Alinhar com o inquérito financeiro.'), findsOneWidget);

      await tester.tap(find.widgetWithText(FilledButton, 'Aprovar v2'));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.widgetWithText(TextField, 'Código da aplicação autenticadora'),
        '123456',
      );
      await tester.pump();
      await tester.tap(find.widgetWithText(FilledButton, 'Aprovar v2').last);
      await tester.pumpAndSettle();
      final aprovar = servidor.pedidos.lastWhere(
        (p) => p.$1 == '/admin/parametros/p-2/aprovar',
      );
      expect(aprovar.$2, {'codigo_totp': '123456'});
    },
  );

  testWidgets('O10: quem propôs não aprova; só pode retirar', (tester) async {
    await abrir(
      tester,
      papel: 'kixi_operador',
      em: '/parametros',
      respostas: {
        '/admin/parametros': () =>
            json(200, estadoParametrosJson(autor: 'o-1')),
      },
    );
    final aprovar = tester.widget<FilledButton>(
      find.widgetWithText(FilledButton, 'Aprovar v2'),
    );
    expect(aprovar.onPressed, isNull);
    expect(find.widgetWithText(OutlinedButton, 'Retirar'), findsOneWidget);
  });

  testWidgets('O10: propor envia só o que muda, com data e justificação', (
    tester,
  ) async {
    final servidor = ServidorFalso();
    servidor.respostas['/admin/parametros'] = () =>
        servidor.pedidos.last.$2 == null
        ? json(200, estadoParametrosJson())
        : json(201, {'id': 'p-3'});
    await abrir(
      tester,
      papel: 'kixi_operador',
      em: '/parametros',
      servidor: servidor,
    );
    await tester.tap(find.text('Propor nova versão'));
    await tester.pumpAndSettle();

    final comissao = find.widgetWithText(TextField, 'Comissão sobre a cabeça');
    expect(tester.widget<TextField>(comissao).controller!.text, '1');
    await tester.enterText(comissao, '1,2');
    await tester.enterText(
      find.widgetWithText(TextField, 'Justificação'),
      'Resposta do inquérito.',
    );
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, 'Propor'));
    await tester.pumpAndSettle();

    final corpo =
        servidor.pedidos
                .lastWhere((p) => p.$1 == '/admin/parametros' && p.$2 != null)
                .$2!
            as Map<String, dynamic>;
    expect(corpo['chave'], 'financeiros');
    expect(corpo['valores'], {'comissao_sobre_cabeca': '0.012'});
    expect(corpo['justificacao'], 'Resposta do inquérito.');
    expect(corpo['vigente_desde'], matches(RegExp(r'^\d{4}-\d{2}-\d{2}$')));
  });

  testWidgets('Operadores: convidar um operador de banco cria uma proposta', (
    tester,
  ) async {
    final servidor = ServidorFalso();
    servidor.respostas.addAll({
      '/admin/operadores': () => json(200, [
        operadorJson('o-1', 'Ana Silva', papel: 'kixi_operador'),
        operadorJson(
          'o-3',
          'Carla Dias',
          papel: 'banco_analista',
          estado: 'convidado',
          banco: 'BPC',
        ),
      ]),
      '/admin/bancos': () => json(200, bancosJson),
      '/admin/propostas': () => servidor.pedidos.last.$2 == null
          ? json(200, <Object>[])
          : json(201, {'id': 'pa-9'}),
    });
    await abrir(
      tester,
      papel: 'kixi_operador',
      em: '/administracao',
      servidor: servidor,
    );

    expect(find.text('Carla Dias'), findsOneWidget);
    expect(find.text('Convidado'), findsOneWidget);
    expect(find.text('(a sua conta)'), findsOneWidget);

    await tester.tap(find.text('Convidar operador'));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextField, 'Nome'), 'Rui Costa');
    await tester.enterText(
      find.widgetWithText(TextField, 'E-mail institucional'),
      'rui.costa@bpc.ao',
    );
    await tester.tap(find.text('Banco').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('BPC · Banco de Poupança e Crédito').last);
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextField, 'Motivo'),
      'Novo analista do BPC.',
    );
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, 'Propor'));
    await tester.pumpAndSettle();

    final corpo =
        servidor.pedidos
                .lastWhere((p) => p.$1 == '/admin/propostas' && p.$2 != null)
                .$2!
            as Map<String, dynamic>;
    expect(corpo['tipo'], 'criar_operador');
    expect(corpo['dados'], {
      'nome_operador': 'Rui Costa',
      'email': 'rui.costa@bpc.ao',
      'papel': 'banco_analista',
      'banco_id': 'b-1',
    });
    expect(find.textContaining('à espera de aprovação'), findsOneWidget);
  });

  testWidgets('Propostas: outro operador aprova com TOTP', (tester) async {
    final servidor = ServidorFalso();
    servidor.respostas.addAll({
      '/admin/operadores': () => json(200, <Object>[]),
      '/admin/bancos': () => json(200, bancosJson),
      '/admin/propostas': () => json(200, [propostaJson()]),
      '/admin/propostas/pa-1/aprovar': () => json(204, null),
    });
    await abrir(
      tester,
      papel: 'kixi_operador',
      em: '/administracao',
      servidor: servidor,
    );
    await tester.tap(find.text('Propostas (1)'));
    await tester.pumpAndSettle();
    expect(find.text('Desativar Carla Dias'), findsOneWidget);
    expect(find.text('Motivo: Saiu da empresa.'), findsOneWidget);

    await tester.tap(find.widgetWithText(FilledButton, 'Aprovar'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextField, 'Código da aplicação autenticadora'),
      '654321',
    );
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, 'Aprovar').last);
    await tester.pumpAndSettle();
    expect(
      servidor.pedidos
          .lastWhere((p) => p.$1 == '/admin/propostas/pa-1/aprovar')
          .$2,
      {'codigo_totp': '654321'},
    );
  });

  testWidgets('Compliance consulta operadores mas não propõe', (tester) async {
    await abrir(
      tester,
      papel: 'kixi_compliance',
      em: '/administracao',
      respostas: {
        '/admin/operadores': () =>
            json(200, [operadorJson('o-3', 'Carla Dias')]),
        '/admin/bancos': () => json(200, bancosJson),
        '/admin/propostas': () => json(200, [propostaJson()]),
      },
    );
    expect(find.text('Carla Dias'), findsOneWidget);
    expect(find.text('Convidar operador'), findsNothing);
    expect(find.byTooltip('Propor alteração'), findsNothing);
    await tester.tap(find.text('Propostas (1)'));
    await tester.pumpAndSettle();
    expect(find.widgetWithText(FilledButton, 'Aprovar'), findsNothing);
  });

  testWidgets('Contas Kixi: o Operador não aprova; o Compliance aprova', (
    tester,
  ) async {
    final respostas = {
      '/admin/operadores': () => json(200, <Object>[]),
      '/admin/bancos': () => json(200, bancosJson),
      '/admin/propostas': () => json(200, [propostaContaKixiJson()]),
      '/admin/propostas/pa-2/aprovar': () => json(204, null),
    };
    await abrir(
      tester,
      papel: 'kixi_operador',
      em: '/administracao',
      respostas: respostas,
    );
    await tester.tap(find.text('Propostas (1)'));
    await tester.pumpAndSettle();
    expect(
      find.text('Criar operador Gil Neto (Financeiro Kixi)'),
      findsOneWidget,
    );
    expect(find.text('Conta da Kixi: aprova-a o Compliance.'), findsOneWidget);
    final aprovar = tester.widget<FilledButton>(
      find.widgetWithText(FilledButton, 'Aprovar'),
    );
    expect(aprovar.onPressed, isNull);
    expect(find.widgetWithText(OutlinedButton, 'Rejeitar'), findsOneWidget);

    final servidor = ServidorFalso()..respostas.addAll(respostas);
    await abrir(
      tester,
      papel: 'kixi_compliance',
      em: '/administracao',
      servidor: servidor,
    );
    await tester.tap(find.text('Propostas (1)'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Aprovar'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextField, 'Código da aplicação autenticadora'),
      '112233',
    );
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, 'Aprovar').last);
    await tester.pumpAndSettle();
    expect(
      servidor.pedidos
          .lastWhere((p) => p.$1 == '/admin/propostas/pa-2/aprovar')
          .$2,
      {'codigo_totp': '112233'},
    );
  });

  testWidgets('Financeiro não vê operadores nem parâmetros', (tester) async {
    await abrir(tester, papel: 'kixi_financeiro', em: '/administracao');
    expect(routerDe(tester).state.uri.path, '/painel');
    expect(find.text('Operadores e bancos'), findsNothing);
  });

  testWidgets('Convite: chave, palavra-passe e código; depois entra', (
    tester,
  ) async {
    final servidor = ServidorFalso();
    servidor.respostas.addAll({
      '/auth/convite/abrir': () => json(200, {
        'nome': 'Rui Costa',
        'email': 'rui.costa@kixicapital.ao',
        'otpauth_uri':
            'otpauth://totp/Kixi:rui?secret=JBSWY3DPEHPK3PXP&issuer=Kixi',
        'expira_em': '2026-10-30T10:00:00Z',
      }),
      '/auth/convite/aceitar': () => json(204, null),
    });
    await abrir(tester, servidor: servidor);
    routerDe(tester).go('/convite#token=tok-123456789012345678');
    await tester.pumpAndSettle();

    expect(
      servidor.pedidos.lastWhere((p) => p.$1 == '/auth/convite/abrir').$2,
      {'token': 'tok-123456789012345678'},
    );
    expect(find.text('Olá, Rui Costa'), findsOneWidget);
    expect(find.text('JBSW Y3DP EHPK 3PXP'), findsOneWidget);

    await tester.enterText(
      find.widgetWithText(TextField, 'Palavra-passe'),
      'frase-longa-segura',
    );
    await tester.enterText(
      find.widgetWithText(TextField, 'Repetir a palavra-passe'),
      'frase-longa-outra',
    );
    await tester.pump();
    expect(find.text('As palavras-passe não coincidem.'), findsOneWidget);
    await tester.enterText(
      find.widgetWithText(TextField, 'Repetir a palavra-passe'),
      'frase-longa-segura',
    );
    await tester.enterText(
      find.widgetWithText(TextField, 'Código da aplicação autenticadora'),
      '111222',
    );
    await tester.pump();
    await tester.tap(find.text('Configurar acesso'));
    await tester.pumpAndSettle();

    expect(
      servidor.pedidos.lastWhere((p) => p.$1 == '/auth/convite/aceitar').$2,
      {
        'token': 'tok-123456789012345678',
        'palavra_passe': 'frase-longa-segura',
        'codigo_totp': '111222',
      },
    );
    expect(find.text('Acesso configurado'), findsOneWidget);
    await tester.tap(find.text('Entrar'));
    await tester.pumpAndSettle();
    expect(routerDe(tester).state.uri.path, '/entrar');
  });

  testWidgets('Convite inválido ou já usado', (tester) async {
    await abrir(
      tester,
      respostas: {
        '/auth/convite/abrir': () => json(400, {
          'code': 'ligacao_invalida',
          'title': 'Ligação inválida',
        }),
      },
    );
    routerDe(tester).go('/convite#token=usado-12345678901234567');
    await tester.pumpAndSettle();
    expect(find.text('Convite inválido'), findsOneWidget);
    expect(find.text('A ligação é inválida ou já expirou.'), findsOneWidget);
  });
}
