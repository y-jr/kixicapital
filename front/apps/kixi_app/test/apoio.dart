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

  /// (método, caminho, query) de cada pedido.
  final consultas = <(String, String, Map<String, dynamic>)>[];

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
    consultas.add((opcoes.method, opcoes.path, opcoes.queryParameters));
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
  // Web: a sessão vem do cookie HttpOnly (POST /auth/refresh), nada fica guardado.
  bool web = false,
  Widget Function()? app,
  // Respostas que têm de estar prontas antes de a app abrir (ex.: o sino).
  void Function(ServidorFalso)? preparar,
}) async {
  // Telemóvel (mockups 01 a 05): 390 × 844.
  tester.view.physicalSize = const Size(390, 844);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);

  final servidor = ServidorFalso();
  servidor.respostas['/me'] = (_) => json(200, perfilJson());
  servidor.respostas['/kixikilas'] = (_) => json(200, mercadoJson([]));
  servidor.respostas['/me/capacidade'] = (_) => json(200, capacidadeJson());
  servidor.respostas['/me/carteira'] = (_) => json(200, carteiraJson());
  servidor.respostas['/me/movimentos'] = (_) => json(200, movimentosJson());
  servidor.respostas['/me/notificacoes/nao-lidas'] = (_) =>
      json(200, {'nao_lidas': 0});
  servidor.respostas['/me/notificacoes/preferencias'] = (_) =>
      json(200, preferenciasJson());
  preparar?.call(servidor);
  final sessao = ArmazenamentoSessaoEmMemoria();
  if (papelComSessao != null && !web) {
    await sessao.guardar(acesso: tokenDe(papelComSessao), refresh: 'r-0');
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
        clienteApiProvider.overrideWith((ref) {
          final cliente = ClienteApi(config: config, sessao: sessao, dio: dio);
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

Map<String, dynamic> capacidadeJson({int compromisso = 15000000}) => {
  'salario_validado': 85000000,
  'compromisso_global': compromisso,
  'capacidade_por_nivel': {
    'terciario': 25500000,
    'secundario': 34000000,
    'primario': 42500000,
  },
  'disponivel_por_nivel': {
    'terciario': 25500000 - compromisso,
    'secundario': 34000000 - compromisso,
    'primario': 42500000 - compromisso,
  },
  'niveis_comprometidos': <String>[],
};

/// Uma página de GET /kixikilas (ecrãs 07 e 19): `{"itens": [...], "proximo_cursor": ...}`.
Map<String, dynamic> mercadoJson(
  List<Map<String, dynamic>> itens, {
  String? proximoCursor,
}) => {'itens': itens, 'proximo_cursor': proximoCursor};

Map<String, dynamic> kixikilaJson({
  String id = 'k-1',
  bool compativel = true,
  String? motivo,
  String? minha,
}) => {
  'id': id,
  'referencia': 'K-1045',
  'banco_criador': 'BPC',
  'nivel': 'terciario',
  'contribuicao_mensal': 10000000,
  'participantes': 6,
  'vagas': 2,
  'duracao_meses': 6,
  'data_inicio': '2026-12-01',
  'data_fim': '2027-05-01',
  'candidaturas_ate': '2026-11-20',
  'recebes': 59400000,
  'compativel': compativel,
  'motivo_bloqueio': motivo,
  'capacidade_disponivel': 10500000,
  'minha_candidatura': minha,
  'minha_candidatura_estado': minha == null ? null : 'em_analise',
};

/// Uma candidatura de GET /me/participacoes (ecrãs 10 e 12).
Map<String, dynamic> candidaturaJson({
  String id = 'c-1',
  String estado = 'em_analise',
  List<int> preferencias = const [1, 3],
  int? posicao,
  String kixikilaEstado = 'publicada',
  String? motivo,
  String? mandatoAceiteEm,
}) => {
  'id': id,
  'kixikila_id': 'k-1',
  'estado': estado,
  'preferencias': preferencias,
  'analise_ate': '2026-11-03T23:59:59+01:00',
  'banco': 'BAI',
  'referencia': 'K-1045',
  'banco_criador': 'BPC',
  'contribuicao_mensal': 10000000,
  'participantes': 6,
  'kixikila_estado': kixikilaEstado,
  'posicao': posicao,
  'recebe_em': posicao == null ? null : '2027-02-25',
  'recebes': 59400000,
  'motivo': motivo,
  'mandato_aceite_em': mandatoAceiteEm,
};

/// GET /candidaturas/{id}/mandato (ecrãs 13 e 14), como no mockup 14.
Map<String, dynamic> mandatoJson({String? aceiteEm}) => {
  'candidatura_id': 'c-1',
  'referencia': 'K-1045',
  'banco_criador': 'BPC',
  'banco': 'BAI',
  'conta_mascarada': '0040 •••• 8901',
  'contribuicao_mensal': 10000000,
  'debitos': 6,
  'total': 60000000,
  'dia_salario': 23,
  'primeiro_debito': '2026-12-28',
  'ultimo_debito': '2027-05-25',
  'posicao': 3,
  'escolha': 2,
  'recebe_em': '2027-02-25',
  'recebes': 59400000,
  'texto':
      'Autorizo o BAI a debitar da conta 0040 •••• 8901 100.000,00 Kz por mês, '
      'em 6 débitos.',
  'versao_texto': '1.2',
  'assinar_ate': '2026-12-07',
  'aceite_em': aceiteEm,
  'calendario': [
    for (final (i, d) in const [
      '2026-12-28',
      '2027-01-25',
      '2027-02-25',
      '2027-03-25',
      '2027-04-26',
      '2027-05-25',
    ].indexed)
      {
        'numero': i + 1,
        'data_liquidacao': d,
        'meu': i == 2,
        'estado': 'agendado',
      },
  ],
};

/// GET /me/carteira com os valores dos mockups 11 e 20.
Map<String, dynamic> carteiraJson() => {
  'comprometido_mes': 15000000,
  'reservado_em_analise': 10000000,
  'salario_validado': 85000000,
  'capacidade_disponivel': 500000,
  'disponivel_por_nivel': {'terciario': 500000},
  'total_contribuido': 95000000,
  'total_recebido': 49500000,
  'proximo_debito': {
    'tipo': 'debito',
    'data': '2026-11-18',
    'valor': 15000000,
    'referencia': 'K-1041',
    'kixikila_id': 'k-41',
    'ciclo': 4,
    'ciclos': 6,
    'posicao': null,
    'condicional': false,
  },
  'proximo_recebimento': {
    'tipo': 'recebimento',
    'data': '2026-11-25',
    'valor': 89100000,
    'referencia': 'K-1041',
    'kixikila_id': 'k-41',
    'ciclo': 4,
    'ciclos': 6,
    'posicao': 4,
    'condicional': false,
  },
};

Map<String, dynamic> movimentoJson(
  String id,
  String tipo,
  String data,
  int valor,
  String descricao, {
  int? ciclo,
  int? ciclos,
  int? comissao,
}) => {
  'id': id,
  'tipo': tipo,
  'data': data,
  'valor': valor,
  'descricao': descricao,
  'referencia': null,
  'kixikila_id': null,
  'banco': tipo == 'contribuicao' ? 'BAI' : null,
  'ciclo': ciclo,
  'ciclos': ciclos,
  'cabeca': comissao == null ? null : valor + comissao,
  'comissao': comissao,
};

/// GET /me/movimentos (ecrã 20).
Map<String, dynamic> movimentosJson({
  String tipo = 'todos',
  String? cursor,
}) => {
  'itens': [
    if (tipo == 'todos' || tipo == 'contribuicoes')
      movimentoJson(
        'm-1',
        'contribuicao',
        '2026-10-26',
        -15000000,
        'Contribuição K-1041',
        ciclo: 3,
        ciclos: 6,
      ),
    if (tipo == 'todos' || tipo == 'recebimentos')
      movimentoJson(
        'm-2',
        'recebimento',
        '2026-06-25',
        49500000,
        'Recebimento K-0987',
        comissao: 500000,
      ),
    if (tipo == 'todos' || tipo == 'taxas')
      movimentoJson('m-3', 'taxa', '2026-05-05', -100000, 'Taxa anual 2026'),
  ],
  'proximo_cursor': null,
  'proximos': cursor != null
      ? <Object>[]
      : [
          {
            'tipo': 'debito',
            'data': '2026-12-21',
            'valor': 10000000,
            'referencia': 'K-1045',
            'kixikila_id': 'k-45',
            'ciclo': 1,
            'ciclos': 6,
            'posicao': null,
            'condicional': true,
          },
        ],
};

Map<String, dynamic> preferenciasJson({
  bool sms = true,
  bool novas = false,
}) => {
  'sms_debitos_recebimentos': sms,
  'novas_kixikilas': novas,
  'obrigatorias': ['cancelamento', 'debito', 'falha', 'mandato', 'seguranca'],
  'sms_desligavel': ['debito', 'recebimento'],
};

/// Desloca até ao widget (a lista do telemóvel é comprida) e toca nele.
Future<void> tocarVisivel(WidgetTester tester, Finder alvo) async {
  await tester.ensureVisible(alvo);
  await tester.pumpAndSettle();
  await tester.tap(alvo);
  await tester.pumpAndSettle();
}
