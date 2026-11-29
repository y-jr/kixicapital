import '../api/cliente_api.dart';

DateTime _data(Object? valor) => DateTime.parse(valor! as String);

/// Níveis de mercado (regra 6.3). Os limites (percentagens) vêm da API.
enum NivelMercado {
  primario('Primário'),
  secundario('Secundário'),
  terciario('Terciário');

  const NivelMercado(this.rotulo);

  final String rotulo;

  /// "Mercado terciário" (cartões do mercado).
  String get mercado => 'Mercado ${rotulo.toLowerCase()}';

  static NivelMercado deValor(String valor) => values.byName(valor);
}

/// Uma kixikila como o participante a vê no mercado (ecrãs 07, 08 e 19).
class KixikilaMercado {
  const KixikilaMercado({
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
    required this.candidaturasAte,
    required this.recebes,
    required this.compativel,
    required this.capacidadeDisponivel,
    this.motivoBloqueio,
    this.minhaCandidatura,
    this.minhaCandidaturaEstado,
  });

  factory KixikilaMercado.deJson(Map<String, dynamic> json) => KixikilaMercado(
    id: json['id'] as String,
    referencia: json['referencia'] as String,
    bancoCriador: json['banco_criador'] as String,
    nivel: NivelMercado.deValor(json['nivel'] as String),
    contribuicaoMensal: json['contribuicao_mensal'] as int,
    participantes: json['participantes'] as int,
    vagas: json['vagas'] as int,
    duracaoMeses: json['duracao_meses'] as int,
    dataInicio: _data(json['data_inicio']),
    dataFim: _data(json['data_fim']),
    candidaturasAte: _data(json['candidaturas_ate']),
    recebes: json['recebes'] as int,
    compativel: json['compativel'] as bool,
    capacidadeDisponivel: json['capacidade_disponivel'] as int,
    motivoBloqueio: json['motivo_bloqueio'] as String?,
    minhaCandidatura: json['minha_candidatura'] as String?,
    minhaCandidaturaEstado: json['minha_candidatura_estado'] as String?,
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
  final DateTime candidaturasAte;

  /// Cabeça − 1% (regra 6.1), calculado pela API.
  final int recebes;
  final bool compativel;
  final int capacidadeDisponivel;

  /// RF-MKT-05: sem_salario_validado | excede_limite | taxa_anual_em_atraso | excecao_aberta
  final String? motivoBloqueio;
  final String? minhaCandidatura;
  final String? minhaCandidaturaEstado;

  int get cabeca => contribuicaoMensal * participantes;
  int get comissao => cabeca - recebes;
}

/// Capacidade do participante (regra 6.3; cartão do mercado).
class Capacidade {
  const Capacidade({
    required this.salarioValidado,
    required this.compromissoGlobal,
    required this.capacidadePorNivel,
    required this.disponivelPorNivel,
  });

  factory Capacidade.deJson(Map<String, dynamic> json) {
    Map<NivelMercado, int> mapa(Object? valor) => {
      for (final e in (valor! as Map<String, dynamic>).entries)
        NivelMercado.deValor(e.key): e.value as int,
    };
    return Capacidade(
      salarioValidado: json['salario_validado'] as int,
      compromissoGlobal: json['compromisso_global'] as int,
      capacidadePorNivel: mapa(json['capacidade_por_nivel']),
      disponivelPorNivel: mapa(json['disponivel_por_nivel']),
    );
  }

  final int salarioValidado;
  final int compromissoGlobal;
  final Map<NivelMercado, int> capacidadePorNivel;
  final Map<NivelMercado, int> disponivelPorNivel;
}

class Candidatura {
  const Candidatura({
    required this.id,
    required this.kixikilaId,
    required this.estado,
    required this.preferencias,
    required this.analiseAte,
    required this.banco,
  });

  factory Candidatura.deJson(Map<String, dynamic> json) => Candidatura(
    id: json['id'] as String,
    kixikilaId: json['kixikila_id'] as String,
    estado: json['estado'] as String,
    preferencias: [for (final p in json['preferencias'] as List) p as int],
    analiseAte: _data(json['analise_ate']),
    banco: json['banco'] as String,
  );

  final String id;
  final String kixikilaId;
  final String estado;
  final List<int> preferencias;
  final DateTime analiseAte;
  final String banco;
}

/// Kixikila no backoffice (O02).
class KixikilaAdmin {
  const KixikilaAdmin({
    required this.id,
    required this.referencia,
    required this.bancoCriador,
    required this.nivel,
    required this.contribuicaoMensal,
    required this.participantes,
    required this.candidaturas,
    required this.dataInicio,
    required this.candidaturasAte,
    required this.diaLiquidacao,
    required this.estado,
    required this.criadaPor,
    this.publicadaPor,
  });

  factory KixikilaAdmin.deJson(Map<String, dynamic> json) => KixikilaAdmin(
    id: json['id'] as String,
    referencia: json['referencia'] as String,
    bancoCriador: json['banco_criador'] as String,
    nivel: NivelMercado.deValor(json['nivel'] as String),
    contribuicaoMensal: json['contribuicao_mensal'] as int,
    participantes: json['participantes'] as int,
    candidaturas: json['candidaturas'] as int,
    dataInicio: _data(json['data_inicio']),
    candidaturasAte: _data(json['candidaturas_ate']),
    diaLiquidacao: json['dia_liquidacao'] as int,
    estado: json['estado'] as String,
    criadaPor: json['criada_por'] as String,
    publicadaPor: json['publicada_por'] as String?,
  );

  final String id;
  final String referencia;
  final String bancoCriador;
  final NivelMercado nivel;
  final int contribuicaoMensal;
  final int participantes;
  final int candidaturas;
  final DateTime dataInicio;
  final DateTime candidaturasAte;
  final int diaLiquidacao;
  final String estado;
  final String criadaPor;
  final String? publicadaPor;
}

/// Pré-visualização do ciclo (O03), com as percentagens dos parâmetros.
class SimulacaoCiclo {
  const SimulacaoCiclo({
    required this.cabeca,
    required this.comissao,
    required this.parteKixi,
    required this.parteBancos,
    required this.liquidoBeneficiario,
  });

  factory SimulacaoCiclo.deJson(Map<String, dynamic> json) => SimulacaoCiclo(
    cabeca: json['cabeca'] as int,
    comissao: json['comissao'] as int,
    parteKixi: json['parte_kixi'] as int,
    parteBancos: json['parte_bancos'] as int,
    liquidoBeneficiario: json['liquido_beneficiario'] as int,
  );

  final int cabeca;
  final int comissao;
  final int parteKixi;
  final int parteBancos;
  final int liquidoBeneficiario;
}

String _iso(DateTime d) =>
    '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-'
    '${d.day.toString().padLeft(2, '0')}';

/// Mercado, candidaturas e kixikilas do backoffice (RF-MKT, RF-CAN).
class ServicoMercado {
  ServicoMercado(this._api);

  final ClienteApi _api;

  Future<List<KixikilaMercado>> mercado({NivelMercado? nivel}) async {
    final lista = await _api.obter<List<dynamic>>(
      '/kixikilas',
      query: {if (nivel != null) 'nivel': nivel.name},
    );
    return [
      for (final k in lista) KixikilaMercado.deJson(k as Map<String, dynamic>),
    ];
  }

  Future<KixikilaMercado> detalhe(String id) async =>
      KixikilaMercado.deJson(await _api.obter('/kixikilas/$id'));

  Future<Capacidade> capacidade() async =>
      Capacidade.deJson(await _api.obter('/me/capacidade'));

  /// RF-CAN-01/03. Repetir com a mesma [chave] não duplica a candidatura (RNF-11).
  Future<Candidatura> candidatar(
    String kixikilaId,
    List<int> preferencias, {
    required String chave,
  }) async => Candidatura.deJson(
    await _api.enviar(
      '/kixikilas/$kixikilaId/candidaturas',
      corpo: {'preferencias': preferencias},
      chaveIdempotencia: chave,
    ),
  );

  Future<void> desistir(String candidaturaId) =>
      _api.apagar<void>('/candidaturas/$candidaturaId');

  Future<List<Candidatura>> minhasParticipacoes() async {
    final lista = await _api.obter<List<dynamic>>('/me/participacoes');
    return [
      for (final c in lista) Candidatura.deJson(c as Map<String, dynamic>),
    ];
  }

  // --- Backoffice (O02, O03) ---

  Future<List<KixikilaAdmin>> listarAdmin({String? estado}) async {
    final lista = await _api.obter<List<dynamic>>(
      '/admin/kixikilas',
      query: {'estado': ?estado},
    );
    return [
      for (final k in lista) KixikilaAdmin.deJson(k as Map<String, dynamic>),
    ];
  }

  Future<KixikilaAdmin> criar({
    required String bancoCriadorId,
    required NivelMercado nivel,
    required int contribuicaoMensal,
    required int participantes,
    required DateTime dataInicio,
    required DateTime candidaturasAte,
    required int diaLiquidacao,
  }) async => KixikilaAdmin.deJson(
    await _api.enviar(
      '/admin/kixikilas',
      corpo: {
        'banco_criador_id': bancoCriadorId,
        'nivel': nivel.name,
        'contribuicao_mensal': contribuicaoMensal,
        'participantes': participantes,
        'data_inicio': _iso(dataInicio),
        'candidaturas_ate': _iso(candidaturasAte),
        'dia_liquidacao': diaLiquidacao,
      },
    ),
  );

  Future<KixikilaAdmin> publicar(String id) async =>
      KixikilaAdmin.deJson(await _api.enviar('/admin/kixikilas/$id/publicar'));

  Future<KixikilaAdmin> cancelar(String id, String motivo) async =>
      KixikilaAdmin.deJson(
        await _api.enviar(
          '/admin/kixikilas/$id/cancelar',
          corpo: {'motivo': motivo},
        ),
      );

  Future<SimulacaoCiclo> simular(
    int contribuicaoMensal,
    int participantes,
  ) async => SimulacaoCiclo.deJson(
    await _api.obter(
      '/admin/kixikilas/simulacao',
      query: {
        'contribuicao_mensal': contribuicaoMensal,
        'participantes': participantes,
      },
    ),
  );
}
