import '../api/cliente_api.dart';

/// Quem fez a ação: um operador (com nome, papel e banco), um participante (só pelo id,
/// RNF-13) ou o sistema (jobs e comandos).
class AtorAuditoria {
  const AtorAuditoria({
    required this.tipo,
    this.papel,
    this.nome,
    this.banco,
    this.ativo,
  });

  factory AtorAuditoria.deJson(Map<String, dynamic> json) => AtorAuditoria(
    tipo: json['tipo'] as String,
    papel: json['papel'] as String?,
    nome: json['nome'] as String?,
    banco: json['banco'] as String?,
    ativo: json['ativo'] as bool?,
  );

  final String tipo;
  final String? papel;
  final String? nome;
  final String? banco;
  final bool? ativo;
}

/// Uma linha de GET /admin/auditoria (O09, RF-BKO-06). `antes` e `depois` trazem só os
/// campos que mudaram; os dados pessoais já vêm como "[omitido]".
class LinhaAuditoria {
  const LinhaAuditoria({
    required this.id,
    required this.em,
    required this.ator,
    required this.quem,
    required this.acao,
    required this.entidade,
    required this.entidadeId,
    this.antes,
    this.depois,
    this.ip,
    this.idCorrelacao,
  });

  factory LinhaAuditoria.deJson(Map<String, dynamic> json) => LinhaAuditoria(
    id: json['id'] as String,
    em: DateTime.parse(json['em'] as String),
    ator: json['ator'] as String,
    quem: AtorAuditoria.deJson(json['quem'] as Map<String, dynamic>),
    acao: json['acao'] as String,
    entidade: json['entidade'] as String,
    entidadeId: json['entidade_id'] as String,
    antes: json['antes'] as Map<String, dynamic>?,
    depois: json['depois'] as Map<String, dynamic>?,
    ip: json['ip'] as String?,
    idCorrelacao: json['id_correlacao'] as String?,
  );

  final String id;
  final DateTime em;
  final String ator;
  final AtorAuditoria quem;
  final String acao;
  final String entidade;
  final String entidadeId;
  final Map<String, dynamic>? antes;
  final Map<String, dynamic>? depois;
  final String? ip;
  final String? idCorrelacao;

  /// Os campos alterados, pela ordem em que aparecem: (campo, antes, depois).
  List<(String, Object?, Object?)> get alteracoes {
    final campos = <String>{...?antes?.keys, ...?depois?.keys};
    return [for (final c in campos) (c, antes?[c], depois?[c])];
  }
}

class PaginaAuditoria {
  const PaginaAuditoria({required this.itens, this.proximoCursor});

  factory PaginaAuditoria.deJson(Map<String, dynamic> json) => PaginaAuditoria(
    itens: [
      for (final l in json['itens'] as List<dynamic>)
        LinhaAuditoria.deJson(l as Map<String, dynamic>),
    ],
    proximoCursor: json['proximo_cursor'] as String?,
  );

  final List<LinhaAuditoria> itens;
  final String? proximoCursor;
}

/// Filtros do O09. `dias`: os últimos N dias (a API aceita até 92).
class FiltroAuditoria {
  const FiltroAuditoria({
    this.dias = 7,
    this.ator,
    this.acao,
    this.entidade,
    this.entidadeId,
  });

  final int dias;
  final String? ator;
  final String? acao;
  final String? entidade;
  final String? entidadeId;

  FiltroAuditoria copiar({
    int? dias,
    String? Function()? ator,
    String? Function()? acao,
    String? Function()? entidade,
    String? Function()? entidadeId,
  }) => FiltroAuditoria(
    dias: dias ?? this.dias,
    ator: ator == null ? this.ator : ator(),
    acao: acao == null ? this.acao : acao(),
    entidade: entidade == null ? this.entidade : entidade(),
    entidadeId: entidadeId == null ? this.entidadeId : entidadeId(),
  );

  Map<String, dynamic> paraQuery(DateTime agora) => {
    'de': agora.toUtc().subtract(Duration(days: dias)).toIso8601String(),
    'ate': agora.toUtc().toIso8601String(),
    'ator': ?_vazioNulo(ator),
    'acao': ?_vazioNulo(acao),
    'entidade': ?_vazioNulo(entidade),
    'entidade_id': ?_vazioNulo(entidadeId),
  };

  static String? _vazioNulo(String? texto) {
    final limpo = texto?.trim();
    return limpo == null || limpo.isEmpty ? null : limpo;
  }

  @override
  bool operator ==(Object other) =>
      other is FiltroAuditoria &&
      other.dias == dias &&
      other.ator == ator &&
      other.acao == acao &&
      other.entidade == entidade &&
      other.entidadeId == entidadeId;

  @override
  int get hashCode => Object.hash(dias, ator, acao, entidade, entidadeId);
}

/// GET /admin/auditoria (só Compliance).
class ServicoAuditoria {
  ServicoAuditoria(this._api);

  final ClienteApi _api;

  /// Uma página. Com `cursor`, a seguinte da mesma pesquisa: o intervalo de datas tem de
  /// ser o mesmo, por isso passa-se o `agora` da primeira página.
  Future<PaginaAuditoria> pesquisar(
    FiltroAuditoria filtro, {
    required DateTime agora,
    String? cursor,
    int limite = 50,
  }) async {
    final json = await _api.obter<Map<String, dynamic>>(
      '/admin/auditoria',
      query: {...filtro.paraQuery(agora), 'limite': limite, 'cursor': ?cursor},
    );
    return PaginaAuditoria.deJson(json);
  }
}
