import 'dart:typed_data';

import '../api/cliente_api.dart';

/// Os relatórios do Backoffice (RF-BKO-05), pelo caminho da API.
enum TipoRelatorio {
  volume('volume', 'Volume'),
  comissaoBanco('comissao-banco', 'Comissão por banco'),
  kixikilasAtivas('kixikilas-ativas', 'Kixikilas ativas'),
  participantes('participantes', 'Participantes'),
  excecoes('excecoes', 'Exceções');

  const TipoRelatorio(this.caminho, this.rotulo);

  final String caminho;
  final String rotulo;

  static TipoRelatorio deCaminho(String caminho) =>
      values.firstWhere((t) => t.caminho == caminho);
}

/// Como se mostra o valor de uma coluna. Um tipo desconhecido mostra-se como texto.
enum TipoColuna {
  texto,
  inteiro,

  /// Cêntimos de Kz (inteiro), formatado como 1.500.000,00 Kz.
  centimos,

  /// Data ISO (AAAA-MM-DD).
  data;

  static TipoColuna deValor(Object? valor) =>
      values.where((t) => t.name == valor).firstOrNull ?? texto;
}

class ColunaRelatorio {
  const ColunaRelatorio({
    required this.chave,
    required this.titulo,
    required this.tipo,
  });

  factory ColunaRelatorio.deJson(Map<String, dynamic> json) => ColunaRelatorio(
    chave: json['chave'] as String,
    titulo: json['titulo'] as String,
    tipo: TipoColuna.deValor(json['tipo']),
  );

  final String chave;
  final String titulo;
  final TipoColuna tipo;
}

/// GET /admin/relatorios/{tipo}. O contrato está isolado aqui: se a API mudar, muda só
/// este `deJson`. Os valores ficam como vêm (cêntimos em `int`); a UI só os formata, sem
/// somar nem recalcular (os totais, se os houver, vêm da API).
class Relatorio {
  const Relatorio({
    required this.tipo,
    required this.colunas,
    required this.linhas,
    required this.geradoEm,
  });

  factory Relatorio.deJson(Map<String, dynamic> json) {
    final colunas = [
      for (final c in json['colunas'] as List<dynamic>)
        ColunaRelatorio.deJson(c as Map<String, dynamic>),
    ];
    return Relatorio(
      tipo: json['tipo'] as String,
      colunas: colunas,
      linhas: [
        for (final l in json['linhas'] as List<dynamic>)
          Map<String, Object?>.from(l as Map<String, dynamic>),
      ],
      geradoEm: DateTime.parse(json['gerado_em'] as String),
    );
  }

  final String tipo;
  final List<ColunaRelatorio> colunas;
  final List<Map<String, Object?>> linhas;
  final DateTime geradoEm;
}

/// Filtros comuns a todos os relatórios: intervalo de datas e banco (opcionais).
class FiltroRelatorio {
  const FiltroRelatorio({this.de, this.ate, this.bancoId});

  final DateTime? de;
  final DateTime? ate;
  final String? bancoId;

  FiltroRelatorio copiar({
    DateTime? Function()? de,
    DateTime? Function()? ate,
    String? Function()? bancoId,
  }) => FiltroRelatorio(
    de: de == null ? this.de : de(),
    ate: ate == null ? this.ate : ate(),
    bancoId: bancoId == null ? this.bancoId : bancoId(),
  );

  Map<String, dynamic> paraQuery() => {
    'de': ?_iso(de),
    'ate': ?_iso(ate),
    'banco': ?bancoId,
  };

  /// Para o nome do ficheiro: "2026-11-01_2026-11-30".
  String get intervalo => [_iso(de) ?? 'inicio', _iso(ate) ?? 'hoje'].join('_');

  @override
  bool operator ==(Object other) =>
      other is FiltroRelatorio &&
      other.de == de &&
      other.ate == ate &&
      other.bancoId == bancoId;

  @override
  int get hashCode => Object.hash(de, ate, bancoId);
}

String? _iso(DateTime? data) => data == null
    ? null
    : '${data.year.toString().padLeft(4, '0')}-'
          '${data.month.toString().padLeft(2, '0')}-'
          '${data.day.toString().padLeft(2, '0')}';

/// RF-BKO-05: relatórios em JSON (para o ecrã) e em CSV (para descarregar).
class ServicoRelatorios {
  ServicoRelatorios(this._api);

  final ClienteApi _api;

  Future<Relatorio> obter(TipoRelatorio tipo, FiltroRelatorio filtro) async =>
      Relatorio.deJson(
        await _api.obter(
          '/admin/relatorios/${tipo.caminho}',
          query: filtro.paraQuery(),
        ),
      );

  /// O CSV gerado pela API, tal como vem (bytes): a app não refaz os valores.
  Future<Uint8List> csv(TipoRelatorio tipo, FiltroRelatorio filtro) =>
      _api.obterBytes(
        '/admin/relatorios/${tipo.caminho}',
        query: {...filtro.paraQuery(), 'formato': 'csv'},
      );

  static String nomeFicheiro(TipoRelatorio tipo, FiltroRelatorio filtro) =>
      'kixi-${tipo.caminho}_${filtro.intervalo}.csv';
}
