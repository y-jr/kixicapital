// Auxiliares dos testes do Backoffice.
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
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
  Size tamanho = const Size(1440, 900),
  Map<String, ResponseBody Function()> respostas = const {},
  // Com sessão, a página onde o teste começa (o Backoffice abre no painel, O01).
  String em = '/kixikilas',
}) async {
  tester.view.physicalSize = tamanho;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final servidor = ServidorFalso()..respostas.addAll(respostas);
  final sessao = ArmazenamentoSessaoEmMemoria();
  if (papel != null) await sessao.guardar(acesso: tokenDe(papel), refresh: 'r');
  final dio = Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'))
    ..httpClientAdapter = servidor;
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        sessaoProvider.overrideWithValue(sessao),
        clienteApiProvider.overrideWithValue(
          ClienteApi(
            config: const KixiConfig(apiUrl: 'http://api.test'),
            sessao: sessao,
            dio: dio,
          ),
        ),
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
