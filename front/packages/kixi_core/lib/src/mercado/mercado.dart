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

  /// RF-MKT-05: sem_salario_validado | salario_abaixo_do_minimo | excede_limite |
  /// taxa_anual_em_atraso | incumprimento_reportado | excecao_aberta
  final String? motivoBloqueio;
  final String? minhaCandidatura;
  final String? minhaCandidaturaEstado;

  int get cabeca => contribuicaoMensal * participantes;
  int get comissao => cabeca - recebes;
}

/// Filtros do mercado (ecrãs 07 e 19), aplicados no servidor. Serve de chave da cache:
/// cada combinação tem a sua lista.
class FiltroMercado {
  const FiltroMercado({this.nivel, this.bancoId, this.soCompativeis = true});

  final NivelMercado? nivel;

  /// Id do banco criador (de `GET /bancos`).
  final String? bancoId;

  /// RF-MKT-04: por omissão só as compatíveis, como no mockup 07.
  final bool soCompativeis;

  Map<String, dynamic> paraQuery() => {
    'nivel': ?nivel?.name,
    'banco': ?bancoId,
    'compativeis': soCompativeis,
  };

  FiltroMercado copiar({
    NivelMercado? Function()? nivel,
    String? Function()? bancoId,
    bool? soCompativeis,
  }) => FiltroMercado(
    nivel: nivel == null ? this.nivel : nivel(),
    bancoId: bancoId == null ? this.bancoId : bancoId(),
    soCompativeis: soCompativeis ?? this.soCompativeis,
  );

  @override
  bool operator ==(Object other) =>
      other is FiltroMercado &&
      other.nivel == nivel &&
      other.bancoId == bancoId &&
      other.soCompativeis == soCompativeis;

  @override
  int get hashCode => Object.hash(nivel, bancoId, soCompativeis);
}

/// Uma página de `GET /kixikilas`: `{"itens": [...], "proximo_cursor": "<cursor>"|null}`
/// (como `/me/movimentos`). Um cursor inválido dá 400 `cursor_invalido`.
class PaginaMercado {
  const PaginaMercado({required this.itens, this.proximoCursor});

  factory PaginaMercado.deJson(Map<String, dynamic> json) => PaginaMercado(
    itens: [
      for (final k in json['itens'] as List)
        KixikilaMercado.deJson(k as Map<String, dynamic>),
    ],
    proximoCursor: json['proximo_cursor'] as String?,
  );

  /// Kixikilas por página.
  static const limitePorOmissao = 30;

  final List<KixikilaMercado> itens;

  /// Cursor da página seguinte; null = não há mais.
  final String? proximoCursor;
}

/// Capacidade do participante (regra 6.3; cartão do mercado).
class Capacidade {
  const Capacidade({
    required this.salarioValidado,
    required this.compromissoGlobal,
    required this.capacidadePorNivel,
    required this.disponivelPorNivel,
    this.niveisComprometidos = const {},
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
      niveisComprometidos: {
        for (final n in (json['niveis_comprometidos'] as List?) ?? const [])
          NivelMercado.deValor(n as String),
      },
    );
  }

  final int salarioValidado;
  final int compromissoGlobal;
  final Map<NivelMercado, int> capacidadePorNivel;
  final Map<NivelMercado, int> disponivelPorNivel;

  /// Regra 6.3: os níveis em que já participa. A capacidade usa o L mais restritivo entre
  /// o nível da kixikila e estes (min(L) × S), por isso já vem aplicada em cada nível.
  final Set<NivelMercado> niveisComprometidos;
}

DateTime? _dataOuNull(Object? valor) =>
    valor == null ? null : DateTime.parse(valor as String);

/// Candidatura e, depois do sorteio, participação (ecrãs 10 e 12).
class Candidatura {
  const Candidatura({
    required this.id,
    required this.kixikilaId,
    required this.estado,
    required this.preferencias,
    required this.analiseAte,
    required this.banco,
    required this.referencia,
    required this.bancoCriador,
    required this.contribuicaoMensal,
    required this.participantes,
    required this.kixikilaEstado,
    required this.recebes,
    this.posicao,
    this.recebeEm,
    this.motivo,
    this.mandatoAceiteEm,
  });

  factory Candidatura.deJson(Map<String, dynamic> json) => Candidatura(
    id: json['id'] as String,
    kixikilaId: json['kixikila_id'] as String,
    estado: json['estado'] as String,
    preferencias: [for (final p in json['preferencias'] as List) p as int],
    analiseAte: _data(json['analise_ate']),
    banco: json['banco'] as String,
    referencia: json['referencia'] as String,
    bancoCriador: json['banco_criador'] as String,
    contribuicaoMensal: json['contribuicao_mensal'] as int,
    participantes: json['participantes'] as int,
    kixikilaEstado: json['kixikila_estado'] as String,
    recebes: json['recebes'] as int,
    posicao: json['posicao'] as int?,
    recebeEm: _dataOuNull(json['recebe_em']),
    motivo: json['motivo'] as String?,
    mandatoAceiteEm: _dataOuNull(json['mandato_aceite_em']),
  );

  final String id;
  final String kixikilaId;
  final String estado;
  final List<int> preferencias;
  final DateTime analiseAte;

  /// O banco do participante, que analisa e debita.
  final String banco;
  final String referencia;
  final String bancoCriador;
  final int contribuicaoMensal;
  final int participantes;
  final String kixikilaEstado;
  final int recebes;
  final int? posicao;

  /// D0 do ciclo em que recebe (RF-ORD-02), depois do sorteio.
  final DateTime? recebeEm;

  /// Mensagem do banco, quando rejeitada (B06).
  final String? motivo;
  final DateTime? mandatoAceiteEm;

  static const _emCurso = {'em_analise', 'aprovada', 'mandato_aceite', 'ativa'};

  /// Separador "Em curso" do ecrã 12; o resto vai para o histórico.
  bool get emCurso => _emCurso.contains(estado);

  /// Até à ordem estar definida (RF-CAN-06, TC-20).
  bool get podeDesistir =>
      (estado == 'em_analise' || estado == 'aprovada') && posicao == null;

  /// Aprovada e sorteada: falta o mandato (RF-CAN-07).
  bool get podeAssinar => estado == 'aprovada' && posicao != null;
}

/// Um mês do calendário (ecrã 13), sem os nomes dos outros participantes.
class CicloDoCalendario {
  const CicloDoCalendario({
    required this.numero,
    required this.dataLiquidacao,
    required this.meu,
    required this.estado,
  });

  factory CicloDoCalendario.deJson(Map<String, dynamic> json) =>
      CicloDoCalendario(
        numero: json['numero'] as int,
        dataLiquidacao: _data(json['data_liquidacao']),
        meu: json['meu'] as bool,
        estado: json['estado'] as String,
      );

  final int numero;
  final DateTime dataLiquidacao;
  final bool meu;
  final String estado;
}

/// Mandato de débito (ecrã 14) e calendário (ecrã 13).
class Mandato {
  const Mandato({
    required this.candidaturaId,
    required this.referencia,
    required this.bancoCriador,
    required this.banco,
    required this.contaMascarada,
    required this.contribuicaoMensal,
    required this.debitos,
    required this.total,
    required this.diaSalario,
    required this.primeiroDebito,
    required this.ultimoDebito,
    required this.posicao,
    required this.escolha,
    required this.recebeEm,
    required this.recebes,
    required this.texto,
    required this.versaoTexto,
    required this.assinarAte,
    required this.aceiteEm,
    required this.calendario,
  });

  factory Mandato.deJson(Map<String, dynamic> json) => Mandato(
    candidaturaId: json['candidatura_id'] as String,
    referencia: json['referencia'] as String,
    bancoCriador: json['banco_criador'] as String,
    banco: json['banco'] as String,
    contaMascarada: json['conta_mascarada'] as String?,
    contribuicaoMensal: json['contribuicao_mensal'] as int,
    debitos: json['debitos'] as int,
    total: json['total'] as int,
    diaSalario: json['dia_salario'] as int,
    primeiroDebito: _data(json['primeiro_debito']),
    ultimoDebito: _data(json['ultimo_debito']),
    posicao: json['posicao'] as int,
    escolha: json['escolha'] as int?,
    recebeEm: _data(json['recebe_em']),
    recebes: json['recebes'] as int,
    texto: json['texto'] as String,
    versaoTexto: json['versao_texto'] as String,
    assinarAte: _dataOuNull(json['assinar_ate']),
    aceiteEm: _dataOuNull(json['aceite_em']),
    calendario: [
      for (final c in json['calendario'] as List)
        CicloDoCalendario.deJson(c as Map<String, dynamic>),
    ],
  );

  final String candidaturaId;
  final String referencia;
  final String bancoCriador;
  final String banco;
  final String? contaMascarada;
  final int contribuicaoMensal;
  final int debitos;
  final int total;

  /// Regra 6.2: o dia de processamento de salários do banco criador. Cada D0 é este dia
  /// mais os dias úteis dos parâmetros (fins de semana e feriados não contam).
  final int diaSalario;
  final DateTime primeiroDebito;
  final DateTime ultimoDebito;
  final int posicao;

  /// 1 = 1.ª escolha; null = nenhuma das escolhidas estava livre.
  final int? escolha;
  final DateTime recebeEm;
  final int recebes;

  /// O texto que se autoriza, vindo do servidor (que grava o seu SHA-256 ao aceitar).
  final String texto;

  /// Volta ao servidor com a aceitação: a versão do texto que o participante leu.
  final String versaoTexto;

  /// Prazo para assinar; depois, o operador pode cancelar a kixikila.
  final DateTime? assinarAte;
  final DateTime? aceiteEm;
  final List<CicloDoCalendario> calendario;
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
    required this.diaSalario,
    required this.estado,
    required this.criadaPor,
    this.publicadaPor,
    this.precisaDecisao = false,
    this.mandatosAte,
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
    diaSalario: json['dia_salario'] as int,
    estado: json['estado'] as String,
    criadaPor: json['criada_por'] as String,
    publicadaPor: json['publicada_por'] as String?,
    precisaDecisao: json['precisa_decisao'] as bool? ?? false,
    mandatosAte: _dataOuNull(json['mandatos_ate']),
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

  /// Regra 6.2: o dia de processamento de salários do banco criador. Cada D0 é este dia
  /// mais os dias úteis dos parâmetros (fins de semana e feriados não contam).
  final int diaSalario;
  final String estado;
  final String criadaPor;
  final String? publicadaPor;

  /// RF-ORD-04: o prazo das candidaturas passou sem encher (ou encheu tarde demais para o
  /// primeiro débito), ou o prazo dos mandatos passou: o operador adia ou cancela.
  final bool precisaDecisao;
  final DateTime? mandatosAte;

  /// Pode cancelar: antes da ordem, ou com a ordem e os mandatos fora do prazo.
  bool get cancelavel =>
      const {'rascunho', 'publicada', 'completa'}.contains(estado) ||
      (estado == 'ordem_definida' && precisaDecisao);

  /// Com a ordem sorteada (O04).
  bool get temOrdem => const {
    'ordem_definida',
    'ativa',
    'suspensa',
    'concluida',
  }.contains(estado);
}

/// Uma linha da ordem sorteada (O04).
class LinhaDaOrdem {
  const LinhaDaOrdem({
    required this.posicao,
    required this.recebeEm,
    required this.participante,
    required this.banco,
    required this.preferencias,
    required this.escolha,
    required this.mandato,
  });

  factory LinhaDaOrdem.deJson(Map<String, dynamic> json) => LinhaDaOrdem(
    posicao: json['posicao'] as int,
    recebeEm: _data(json['recebe_em']),
    participante: json['participante'] as String,
    banco: json['banco'] as String,
    preferencias: [for (final p in json['preferencias'] as List) p as int],
    escolha: json['escolha'] as int?,
    mandato: json['mandato'] as String,
  );

  final int posicao;
  final DateTime recebeEm;
  final String participante;
  final String banco;
  final List<int> preferencias;
  final int? escolha;

  /// por_assinar | aceite
  final String mandato;
}

/// O04 · kixikila com a ordem sorteada.
class OrdemKixikila {
  const OrdemKixikila({
    required this.kixikila,
    required this.fechadaEm,
    required this.compromisso,
    required this.segredo,
    required this.semente,
    required this.ordemSorteio,
    required this.linhas,
    required this.mandatosAceites,
    required this.bancos,
    required this.comissaoBancosPorCiclo,
  });

  factory OrdemKixikila.deJson(Map<String, dynamic> json) => OrdemKixikila(
    kixikila: KixikilaAdmin.deJson(json['kixikila'] as Map<String, dynamic>),
    fechadaEm: _data(json['fechada_em']),
    compromisso: json['compromisso'] as String,
    segredo: json['segredo'] as String,
    semente: json['semente'] as String,
    ordemSorteio: [for (final n in json['ordem_sorteio'] as List) n as String],
    linhas: [
      for (final l in json['linhas'] as List)
        LinhaDaOrdem.deJson(l as Map<String, dynamic>),
    ],
    mandatosAceites: json['mandatos_aceites'] as int,
    bancos: {
      for (final e in (json['bancos'] as Map<String, dynamic>).entries)
        e.key: e.value as int,
    },
    comissaoBancosPorCiclo: json['comissao_bancos_por_ciclo'] as int,
  );

  final KixikilaAdmin kixikila;
  final DateTime fechadaEm;

  /// Regra 6.4: SHA-256 do segredo, publicado antes do sorteio.
  final String compromisso;

  /// Revelado depois do sorteio: semente = SHA-256(referência | fecho | segredo).
  final String segredo;
  final String semente;
  final List<String> ordemSorteio;
  final List<LinhaDaOrdem> linhas;
  final int mandatosAceites;
  final Map<String, int> bancos;
  final int comissaoBancosPorCiclo;
}

/// Pré-visualização do ciclo (O03), com as percentagens dos parâmetros. Os valores vêm
/// todos da API (regra 8): a app só os mostra.
class SimulacaoCiclo {
  const SimulacaoCiclo({
    required this.cabeca,
    required this.comissao,
    required this.parteKixi,
    required this.parteBancos,
    required this.liquidoBeneficiario,
    required this.iva,
    required this.receitaKixi,
  });

  factory SimulacaoCiclo.deJson(Map<String, dynamic> json) => SimulacaoCiclo(
    cabeca: json['cabeca'] as int,
    comissao: json['comissao'] as int,
    parteKixi: json['parte_kixi'] as int,
    parteBancos: json['parte_bancos'] as int,
    liquidoBeneficiario: json['liquido_beneficiario'] as int,
    iva: json['iva'] as int,
    receitaKixi: json['receita_kixi'] as int,
  );

  final int cabeca;
  final int comissao;

  /// K, com o IVA incluído (regra 6.1).
  final int parteKixi;
  final int parteBancos;
  final int liquidoBeneficiario;

  /// IVA contido em K (questão 10), calculado pela API.
  final int iva;

  /// K − IVA.
  final int receitaKixi;
}

String _iso(DateTime d) =>
    '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-'
    '${d.day.toString().padLeft(2, '0')}';

/// Mercado, candidaturas e kixikilas do backoffice (RF-MKT, RF-CAN).
class ServicoMercado {
  ServicoMercado(this._api);

  final ClienteApi _api;

  /// Uma página do mercado (RF-MKT-03 a 05). Os filtros aplicam-se no servidor; o
  /// [cursor] é o `proximo_cursor` da página anterior (null = do início).
  Future<PaginaMercado> mercado({
    FiltroMercado filtro = const FiltroMercado(),
    String? cursor,
    int limite = PaginaMercado.limitePorOmissao,
  }) async => PaginaMercado.deJson(
    await _api.obter<Map<String, dynamic>>(
      '/kixikilas',
      query: {...filtro.paraQuery(), 'limite': limite, 'cursor': ?cursor},
    ),
  );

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

  /// Ecrãs 13 e 14.
  Future<Mandato> mandato(String candidaturaId) async =>
      Mandato.deJson(await _api.obter('/candidaturas/$candidaturaId/mandato'));

  /// Código SMS para assinar o mandato (confirmação reforçada). Devolve o desafio.
  Future<String> pedirCodigoMandato(String candidaturaId) async {
    final r = await _api.enviar<Map<String, dynamic>>(
      '/candidaturas/$candidaturaId/mandato/codigo',
    );
    return r['desafio_id'] as String;
  }

  /// RF-CAN-07: "Li e autorizo", com o código SMS. Repetir não muda nada (RNF-11).
  Future<Mandato> assinarMandato(
    String candidaturaId, {
    required String versaoTexto,
    required String desafioId,
    required String codigo,
  }) async => Mandato.deJson(
    await _api.enviar(
      '/candidaturas/$candidaturaId/mandato',
      corpo: {
        'aceito': true,
        'versao_texto': versaoTexto,
        'desafio_id': desafioId,
        'codigo': codigo,
      },
    ),
  );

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

  /// RF-ORD-04: a kixikila não encheu e o operador dá-lhe mais tempo.
  Future<KixikilaAdmin> adiar(
    String id, {
    required DateTime dataInicio,
    required DateTime candidaturasAte,
    required String motivo,
  }) async => KixikilaAdmin.deJson(
    await _api.enviar(
      '/admin/kixikilas/$id/adiar',
      corpo: {
        'data_inicio': _iso(dataInicio),
        'candidaturas_ate': _iso(candidaturasAte),
        'motivo': motivo,
      },
    ),
  );

  /// O04.
  Future<OrdemKixikila> ordem(String id) async =>
      OrdemKixikila.deJson(await _api.obter('/admin/kixikilas/$id/ordem'));

  /// O04 · "Reproduzir sorteio": true se o resultado gravado coincide.
  Future<bool> reproduzirOrdem(String id) async {
    final r = await _api.obter<Map<String, dynamic>>(
      '/admin/kixikilas/$id/ordem/reproducao',
    );
    return r['coincide'] as bool;
  }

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
