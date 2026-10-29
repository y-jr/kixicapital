/// Erro devolvido pela API no formato RFC 9457 (application/problem+json).
class ProblemaApi implements Exception {
  const ProblemaApi({
    required this.status,
    required this.codigo,
    required this.titulo,
    this.detalhe,
  });

  factory ProblemaApi.deJson(int status, Object? corpo) {
    if (corpo is Map<String, dynamic>) {
      return ProblemaApi(
        status: (corpo['status'] as int?) ?? status,
        codigo: (corpo['code'] as String?) ?? 'desconhecido',
        titulo: (corpo['title'] as String?) ?? 'Erro',
        detalhe: corpo['detail'] as String?,
      );
    }
    return ProblemaApi(status: status, codigo: 'desconhecido', titulo: 'Erro');
  }

  final int status;
  final String codigo;
  final String titulo;
  final String? detalhe;

  bool get naoAutenticado => status == 401;

  @override
  String toString() => 'ProblemaApi($status, $codigo): ${detalhe ?? titulo}';
}
