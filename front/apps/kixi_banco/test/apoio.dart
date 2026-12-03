// Auxiliares dos testes do Portal do Banco.
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_banco/app.dart';
import 'package:kixi_banco/router.dart';
import 'package:kixi_core/kixi_core.dart';

class ServidorFalso implements HttpClientAdapter {
  final respostas = <String, ResponseBody Function()>{
    '/banco/validacoes': () => json(200, []),
    '/banco/candidaturas': () => json(200, []),
    '/banco/painel': () => json(200, {
      'validacoes_pendentes': 0,
      'candidaturas_pendentes': 0,
      'clientes_ativos': 0,
      'prazos': <Object>[],
      'contribuicoes_mes': {
        'total': 0,
        'creditadas': 0,
        'em_falta': 0,
        'valor': 0,
      },
      'proximo_ciclo': null,
    }),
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

ResponseBody json(int status, Object? corpo) => ResponseBody.fromString(
  corpo == null ? '' : jsonEncode(corpo),
  status,
  headers: {
    'content-type': ['application/json'],
  },
);

String tokenDe(String papel) {
  String parte(Map<String, Object?> m) =>
      base64Url.encode(utf8.encode(jsonEncode(m))).replaceAll('=', '');
  return '${parte({'alg': 'HS256'})}.'
      '${parte({'sub': 'o-1', 'papel': papel, 'banco': 'b-1'})}.x';
}

Future<(ServidorFalso, ArmazenamentoSessaoEmMemoria)> abrir(
  WidgetTester tester, {
  String? papel,
  // Web: a sessão vem do cookie HttpOnly (POST /auth/refresh), nada fica guardado.
  bool web = false,
  Size tamanho = const Size(1440, 900),
  Map<String, ResponseBody Function()> respostas = const {},
  // Com sessão, a página onde o teste começa (o portal abre no painel, B02).
  String em = '/validacoes',
}) async {
  tester.view.physicalSize = tamanho;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final servidor = ServidorFalso()..respostas.addAll(respostas);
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
      ],
      child: const KixiBancoApp(),
    ),
  );
  await tester.pumpAndSettle();
  if (papel != null) {
    ProviderScope.containerOf(tester.element(find.byType(KixiBancoApp)))
        .read(routerProvider)
        .go(em);
    await tester.pumpAndSettle();
  }
  return (servidor, sessao);
}

Future<void> preencher(WidgetTester tester, String codigo) async {
  await tester.enterText(
    find.widgetWithText(TextField, 'E-mail institucional'),
    'carlos.mendes@bancobai.ao',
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
