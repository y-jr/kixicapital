/// Níveis de mercado e limite de comprometimento (regra 6.3; mapeamento a confirmar).
enum NivelMercado {
  primario('primario', 'Mercado primário'),
  secundario('secundario', 'Mercado secundário'),
  terciario('terciario', 'Mercado terciário');

  const NivelMercado(this.valor, this.rotulo);

  final String valor;
  final String rotulo;

  static NivelMercado deValor(String valor) =>
      values.firstWhere((n) => n.valor == valor);
}

/// Kixikila tal como aparece no Mercado (GET /kixikilas). Valores em cêntimos.
class KixikilaResumo {
  const KixikilaResumo({
    required this.id,
    required this.referencia,
    required this.bancoCriador,
    required this.nivel,
    required this.contribuicaoMensal,
    required this.participantes,
    required this.vagas,
    required this.duracaoMeses,
    required this.dataInicio,
    required this.dataFim,
    required this.compativel,
    this.motivoBloqueio,
  });

  factory KixikilaResumo.deJson(Map<String, dynamic> json) => KixikilaResumo(
    id: json['id'] as String,
    referencia: json['referencia'] as String,
    bancoCriador: json['banco_criador'] as String,
    nivel: NivelMercado.deValor(json['nivel'] as String),
    contribuicaoMensal: json['contribuicao_mensal'] as int,
    participantes: json['participantes'] as int,
    vagas: json['vagas'] as int,
    duracaoMeses: json['duracao_meses'] as int,
    dataInicio: DateTime.parse(json['data_inicio'] as String),
    dataFim: DateTime.parse(json['data_fim'] as String),
    compativel: json['compativel'] as bool,
    motivoBloqueio: json['motivo_bloqueio'] as String?,
  );

  final String id;
  final String referencia;
  final String bancoCriador;
  final NivelMercado nivel;
  final int contribuicaoMensal;
  final int participantes;
  final int vagas;
  final int duracaoMeses;
  final DateTime dataInicio;
  final DateTime dataFim;
  final bool compativel;
  final String? motivoBloqueio;

  /// Cabeça bruta e líquida (1% descontado na liquidação, regra 6.1). Só para mostrar:
  /// o valor oficial é sempre o calculado pelo backend.
  int get cabeca => contribuicaoMensal * participantes;
  int get cabecaLiquidaEstimada => cabeca - (cabeca / 100).round();
}
