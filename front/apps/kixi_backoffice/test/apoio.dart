// Auxiliares dos testes do Backoffice.
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart' show Override;
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_backoffice/app.dart';
import 'package:kixi_backoffice/router.dart';
import 'package:kixi_core/kixi_core.dart';

class ServidorFalso implements HttpClientAdapter {
  final respostas = <String, ResponseBody Function()>{
    '/admin/kixikilas': () => json(200, []),
    '/admin/painel': () => json(200, painelJson()),
    '/bancos': () => json(200, [
      {'id': 'b-1', 'codigo': 'BPC', 'nome': 'Banco de Poupança e Crédito'},
    ]),
  };

  /// (caminho, corpo, query, cabeçalhos).
  final pedidos =
      <(String, Object?, Map<String, dynamic>, Map<String, dynamic>)>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions opcoes,
    Stream<Uint8List>? corpo,
    Future<void>? cancelar,
  ) async {
    pedidos.add((
      opcoes.path,
      opcoes.data,
      opcoes.queryParameters,
      opcoes.headers,
    ));
    return respostas[opcoes.path]?.call() ??
        ResponseBody.fromString('{"code":"nao_existe"}', 404);
  }

  @override
  void close({bool force = false}) {}
}

/// GET /admin/painel (O01).
Map<String, dynamic> painelJson({
  int lotes = 0,
  int excecoes = 0,
  bool equilibrado = true,
}) => {
  'lotes_por_aprovar': lotes,
  'valor_por_aprovar': lotes * 6480000,
  'excecoes_por_resolver': excecoes,
  'excecoes_por_tipo': {if (excecoes > 0) 'contribuicao_em_falta': excecoes},
  'balancete': {
    'equilibrado': equilibrado,
    'total': 0,
    'transacoes_desequilibradas': 0,
    'contas_com_natureza_errada': 0,
    'verificado_em': '2026-11-30T10:20:00Z',
  },
  'cabecas_pagas_mes': 36,
  'valor_pago_mes': 2160000000,
  // RF-BKO-05 (S5): os valores do mockup O01.
  'receitas': {
    'mes_atual': {
      'mes': '2026-10',
      'comissoes_liquidas': 13263158,
      'iva_comissoes': 1856842,
      'taxas_liquidas': 11578947,
      'iva_taxas': 1621053,
    },
    'mes_anterior': {
      'mes': '2026-09',
      'comissoes_liquidas': 8719298,
      'iva_comissoes': 1220702,
      'taxas_liquidas': 0,
      'iva_taxas': 0,
    },
  },
  'cabecas_por_mes': [
    for (final (mes, valor) in const [
      ('2026-05', 0),
      ('2026-06', 200000000),
      ('2026-07', 310000000),
      ('2026-08', 860000000),
      ('2026-09', 1420000000),
      ('2026-10', 2160000000),
    ])
      {'mes': mes, 'cabecas_pagas': valor ~/ 60000000, 'valor_pago': valor},
  ],
};

ResponseBody json(int status, Object? corpo) => ResponseBody.fromString(
  corpo == null ? '' : jsonEncode(corpo),
  status,
  headers: {
    'content-type': ['application/json'],
  },
);

String tokenDe(String papel, {String sub = 'o-1'}) {
  String parte(Map<String, Object?> m) =>
      base64Url.encode(utf8.encode(jsonEncode(m))).replaceAll('=', '');
  return '${parte({'alg': 'HS256'})}.'
      '${parte({'sub': sub, 'papel': papel, 'banco': null})}.x';
}

Future<(ServidorFalso, ArmazenamentoSessaoEmMemoria)> abrir(
  WidgetTester tester, {
  String? papel,
  // Web: a sessão vem do cookie HttpOnly (POST /auth/refresh), nada fica guardado.
  bool web = false,
  Size tamanho = const Size(1440, 900),
  Map<String, ResponseBody Function()> respostas = const {},
  // Com sessão, a página onde o teste começa (o Backoffice abre no painel, O01).
  String em = '/kixikilas',
  // Um servidor já criado (quando as respostas precisam de ver os pedidos).
  ServidorFalso? servidor,
  List<Override> overrides = const [],
}) async {
  tester.view.physicalSize = tamanho;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  servidor = (servidor ?? ServidorFalso())..respostas.addAll(respostas);
  final sessao = ArmazenamentoSessaoEmMemoria();
  if (papel != null && !web) {
    await sessao.guardar(acesso: tokenDe(papel), refresh: 'r');
  }
  final config = KixiConfig(apiUrl: 'http://api.test', refreshEmCookie: web);
  final dio = Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'))
    ..httpClientAdapter = servidor;
  await tester.pumpWidget(
    ProviderScope(
      // A mesma política de novas tentativas das apps (sem repetir 4xx).
      retry: novaTentativa,
      overrides: [
        configProvider.overrideWithValue(config),
        sessaoProvider.overrideWithValue(sessao),
        clienteApiProvider.overrideWithValue(
          ClienteApi(config: config, sessao: sessao, dio: dio),
        ),
        ...overrides,
      ],
      child: const KixiBackofficeApp(),
    ),
  );
  await tester.pumpAndSettle();
  if (papel != null) {
    ProviderScope.containerOf(tester.element(find.byType(KixiBackofficeApp)))
        .read(routerProvider)
        .go(em);
    await tester.pumpAndSettle();
  }
  return (servidor, sessao);
}

Future<void> preencher(WidgetTester tester, String codigo) async {
  await tester.enterText(
    find.widgetWithText(TextField, 'E-mail institucional'),
    'ana.silva@kixicapital.ao',
  );
  await tester.enterText(
    find.widgetWithText(TextField, 'Palavra-passe'),
    'frase-longa-segura',
  );
  await tester.enterText(
    find.widgetWithText(TextField, 'Código da aplicação autenticadora'),
    codigo,
  );
  await tester.pump();
}

/// O router da app aberta pelo [abrir].
GoRouter routerDe(WidgetTester tester) =>
    ProviderScope.containerOf(tester.element(find.byType(KixiBackofficeApp)))
        .read(routerProvider);
