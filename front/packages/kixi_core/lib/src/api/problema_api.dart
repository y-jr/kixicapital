/// Erro devolvido pela API no formato RFC 9457 (application/problem+json).
class ProblemaApi implements Exception {
  const ProblemaApi({
    required this.status,
    required this.codigo,
    required this.titulo,
    this.detalhe,
    this.campos = const [],
    this.repetirEm,
    this.dados = const {},
  });

  factory ProblemaApi.deJson(int status, Object? corpo, {String? retryAfter}) {
    final repetirEm = int.tryParse(retryAfter ?? '');
    if (corpo is Map<String, dynamic>) {
      final campos = corpo['campos'];
      return ProblemaApi(
        status: (corpo['status'] as int?) ?? status,
        codigo: (corpo['code'] as String?) ?? 'desconhecido',
        titulo: (corpo['title'] as String?) ?? 'Erro',
        detalhe: corpo['detail'] as String?,
        campos: [
          if (campos is List)
            for (final c in campos)
              if (c is Map && c['campo'] is String) c['campo'] as String,
        ],
        repetirEm: repetirEm == null ? null : Duration(seconds: repetirEm),
        dados: corpo,
      );
    }
    return ProblemaApi(
      status: status,
      codigo: 'desconhecido',
      titulo: 'Erro',
      repetirEm: repetirEm == null ? null : Duration(seconds: repetirEm),
    );
  }

  /// Sem resposta do servidor (sem rede, tempo esgotado).
  static const semLigacao = ProblemaApi(
    status: 0,
    codigo: 'sem_ligacao',
    titulo: 'Sem ligação',
  );

  final int status;
  final String codigo;
  final String titulo;
  final String? detalhe;

  /// Campos inválidos (erro 422 `dados_invalidos`), ex.: `['telefone']`.
  final List<String> campos;

  /// Cabeçalho `Retry-After` (429, 423).
  final Duration? repetirEm;

  /// O corpo completo, com os campos extra de alguns erros (ex.: os valores do erro de
  /// capacidade, ecrã 17: `compromisso_atual`, `total`, `limite`).
  final Map<String, dynamic> dados;

  int? inteiro(String campo) =>
      dados[campo] is int ? dados[campo] as int : null;

  bool get naoAutenticado => status == 401;

  @override
  String toString() => 'ProblemaApi($status, $codigo): ${detalhe ?? titulo}';
}
