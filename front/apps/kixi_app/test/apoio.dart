import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_app/app.dart';
import 'package:kixi_core/kixi_core.dart';

/// Servidor falso ao nível do Dio: os testes passam pelo cliente real da API.
class ServidorFalso implements HttpClientAdapter {
  final respostas = <String, ResponseBody Function(Map<String, dynamic>)>{};
  final pedidos = <(String, Map<String, dynamic>)>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions opcoes,
    Stream<Uint8List>? corpo,
    Future<void>? cancelar,
  ) async {
    final dados = opcoes.data is Map<String, dynamic>
        ? opcoes.data as Map<String, dynamic>
        : <String, dynamic>{};
    pedidos.add((opcoes.path, dados));
    final resposta = respostas[opcoes.path];
    return resposta == null
        ? json(404, {'code': 'nao_existe'})
        : resposta(dados);
  }

  @override
  void close({bool force = false}) {}
}

ResponseBody json(
  int status,
  Object? corpo, {
  Map<String, String> cabecalhos = const {},
}) => ResponseBody.fromString(
  corpo == null ? '' : jsonEncode(corpo),
  status,
  headers: {
    'content-type': ['application/json'],
    for (final c in cabecalhos.entries) c.key: [c.value],
  },
);

String tokenDe(String papel, {String sub = 'u-1', String? banco}) {
  String parte(Map<String, Object?> m) =>
      base64Url.encode(utf8.encode(jsonEncode(m))).replaceAll('=', '');
  return '${parte({'alg': 'HS256'})}.'
      '${parte({'sub': sub, 'papel': papel, 'banco': banco})}.x';
}

/// Abre a app com o servidor falso e uma sessão em memória (opcionalmente já aberta).
Future<(ServidorFalso, ArmazenamentoSessaoEmMemoria)> abrirApp(
  WidgetTester tester, {
  String? papelComSessao,
  Widget Function()? app,
}) async {
  // Telemóvel (mockups 01 a 05): 390 × 844.
  tester.view.physicalSize = const Size(390, 844);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);

  final servidor = ServidorFalso();
  servidor.respostas['/me'] = (_) => json(200, perfilJson());
  final sessao = ArmazenamentoSessaoEmMemoria();
  if (papelComSessao != null) {
    await sessao.guardar(acesso: tokenDe(papelComSessao), refresh: 'r-0');
  }
  final dio = Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'))
    ..httpClientAdapter = servidor;
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        sessaoProvider.overrideWithValue(sessao),
        clienteApiProvider.overrideWith((ref) {
          final cliente = ClienteApi(
            config: const KixiConfig(apiUrl: 'http://api.test'),
            sessao: sessao,
            dio: dio,
          );
          cliente.aoTerminarSessao = () =>
              ref.read(utilizadorAtualProvider.notifier).terminada();
          return cliente;
        }),
      ],
      child: app?.call() ?? const KixiApp(),
    ),
  );
  await tester.pumpAndSettle();
  return (servidor, sessao);
}

/// Resposta do GET /me (RF-ONB-05).
Map<String, dynamic> perfilJson({
  String estado = 'aprovada',
  String? motivo,
  int? salario = 85000000,
}) => {
  'id': 'u-1',
  'nome_completo': 'Joana Tchikuteni',
  'email': 'joana@email.ao',
  'email_verificado': true,
  'telefone': '+244923555121',
  'conta_mascarada': '0040 •••• 8901',
  'validacao': {
    'estado': estado,
    'banco_nome': 'BAI',
    'pedido_em': '2026-10-28T14:02:00Z',
    'prazo_decisao': '2026-10-30',
    'decidido_em': estado == 'pendente' ? null : '2026-10-29T10:00:00Z',
    'salario_validado': estado == 'aprovada' ? salario : null,
    'expira_em': estado == 'aprovada' ? '2027-10-29T10:00:00Z' : null,
    'motivo': motivo,
  },
};
