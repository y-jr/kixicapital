import '../api/cliente_api.dart';

DateTime _data(Object? valor) => DateTime.parse(valor! as String);

DateTime? _dataOuNull(Object? valor) =>
    valor == null ? null : DateTime.parse(valor as String);

String _iso(DateTime d) =>
    '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-'
    '${d.day.toString().padLeft(2, '0')}';

List<T> _lista<T>(Object? valor, T Function(Map<String, dynamic>) deJson) => [
  for (final v in valor! as List) deJson(v as Map<String, dynamic>),
];

// --- Exceções (comuns ao banco e ao backoffice) -------------------------------------------

/// Tipos de exceção da CLKC (regra 6.5) com o rótulo do O07.
const rotulosTipoExcecao = {
  'contribuicao_em_falta': 'Contribuição em falta',
  'incumprimento_reportado': 'Incumprimento reportado pelo banco',
  'envio_falhado': 'Envio falhado',
  'ficheiro_rejeitado': 'Ficheiro rejeitado',
  'referencia_desconhecida': 'Referência desconhecida',
  'valor_divergente': 'Valor divergente',
  'pagamento_falhado': 'Pagamento falhado',
  'balancete_desequilibrado': 'Balancete desequilibrado',
  'envio_incerto': 'Envio incerto',
  'envio_inesperado': 'Envio inesperado',
  'mensagem_recusada': 'Mensagem recusada pelo gateway',
  'cobranca_fora_do_padrao': 'Cobrança fora do padrão',
  'conta_destino_em_falta': 'Conta de destino em falta',
  'retorno_divergente': 'Retorno divergente',
};

/// Resolver um `envio_incerto` exige dizer se o ficheiro chegou ao banco.
const decisoesEnvioIncerto = [
  (
    'nao_chegou',
    'O banco não recebeu o ficheiro (gera um lote novo, por aprovar)',
  ),
  ('chegou', 'O banco confirmou que recebeu'),
];

String rotuloTipoExcecao(String tipo) => rotulosTipoExcecao[tipo] ?? tipo;

/// Uma exceção na lista do O07.
class ExcecaoResumo {
  const ExcecaoResumo({
    required this.id,
    required this.tipo,
    required this.estado,
    required this.abertaEm,
    required this.resolucaoAutomatica,
    this.bancoId,
    this.banco,
    this.cicloId,
    this.referenciaKixikila,
    this.cicloNumero,
    this.contribuicaoId,
    this.loteId,
    this.ficheiroId,
    this.detalhe,
    this.escaladaEm,
    this.resolvidaEm,
  });

  factory ExcecaoResumo.deJson(Map<String, dynamic> json) => ExcecaoResumo(
    id: json['id'] as String,
    tipo: json['tipo'] as String,
    estado: json['estado'] as String,
    bancoId: json['banco_id'] as String?,
    banco: json['banco'] as String?,
    cicloId: json['ciclo_id'] as String?,
    referenciaKixikila: json['referencia_kixikila'] as String?,
    cicloNumero: json['ciclo_numero'] as int?,
    contribuicaoId: json['contribuicao_id'] as String?,
    loteId: json['lote_id'] as String?,
    ficheiroId: json['ficheiro_id'] as String?,
    detalhe: json['detalhe'] as String?,
    abertaEm: _data(json['aberta_em']),
    escaladaEm: _dataOuNull(json['escalada_em']),
    resolvidaEm: _dataOuNull(json['resolvida_em']),
    resolucaoAutomatica: json['resolucao_automatica'] as bool? ?? false,
  );

  final String id;
  final String tipo;

  /// aberta | escalada | resolvida
  final String estado;

  /// O banco responsável (regra 6.5).
  final String? bancoId;
  final String? banco;
  final String? cicloId;
  final String? referenciaKixikila;
  final int? cicloNumero;
  final String? contribuicaoId;
  final String? loteId;
  final String? ficheiroId;

  /// Código curto, sem dados pessoais.
  final String? detalhe;
  final DateTime abertaEm;
  final DateTime? escaladaEm;
  final DateTime? resolvidaEm;
  final bool resolucaoAutomatica;

  bool get porResolver => estado != 'resolvida';

  /// "K-1039 · ciclo 3", ou o banco, quando não há ciclo.
  String get referencia {
    if (referenciaKixikila != null) {
      return cicloNumero == null
          ? referenciaKixikila!
          : '$referenciaKixikila · ciclo $cicloNumero';
    }
    return banco ?? '—';
  }
}

/// Um passo da cronologia de uma exceção (tabela `excecao_evento`).
class EventoExcecao {
  const EventoExcecao({
    required this.evento,
    required this.ator,
    required this.em,
    this.nota,
  });

  factory EventoExcecao.deJson(Map<String, dynamic> json) => EventoExcecao(
    evento: json['evento'] as String,
    ator: json['ator'] as String,
    nota: json['nota'] as String?,
    em: _data(json['em']),
  );

  /// aberta | escalada | resolvida | resolvida_auto | reaberta
  final String evento;

  /// `<papel>:<id>` ou `job:<nome>`.
  final String ator;
  final String? nota;
  final DateTime em;

  /// "aberta automaticamente", "escalada por kixi_financeiro"…
  String get rotulo {
    final job = ator.startsWith('job:');
    final papel = ator.split(':').first;
    return switch (evento) {
      'aberta' => job ? 'Aberta automaticamente' : 'Aberta por $papel',
      'escalada' => 'Escalada',
      'resolvida' => 'Resolvida manualmente',
      'resolvida_auto' => 'Resolvida automaticamente',
      'reaberta' => 'Reaberta',
      _ => evento,
    };
  }
}

/// O07: a exceção com a cronologia.
class ExcecaoDetalhe {
  const ExcecaoDetalhe({
    required this.excecao,
    required this.cronologia,
    this.notaResolucao,
    this.resolvidaPor,
  });

  factory ExcecaoDetalhe.deJson(Map<String, dynamic> json) => ExcecaoDetalhe(
    excecao: ExcecaoResumo.deJson(json['excecao'] as Map<String, dynamic>),
    notaResolucao: json['nota_resolucao'] as String?,
    resolvidaPor: json['resolvida_por'] as String?,
    cronologia: _lista(json['cronologia'], EventoExcecao.deJson),
  );

  final ExcecaoResumo excecao;
  final String? notaResolucao;
  final String? resolvidaPor;
  final List<EventoExcecao> cronologia;
}

// --- B07, B08: ciclos do banco (RF-BKO-02) ---------------------------------------------------

/// KPIs do B07.
class KpisCiclos {
  const KpisCiclos({
    required this.comissaoMes,
    required this.falhasUltimosCiclos,
    required this.ciclosConsiderados,
    this.proximoD5,
    this.proximoD0,
  });

  factory KpisCiclos.deJson(Map<String, dynamic> json) => KpisCiclos(
    proximoD5: _dataOuNull(json['proximo_d5']),
    proximoD0: _dataOuNull(json['proximo_d0']),
    comissaoMes: json['comissao_mes'] as int,
    falhasUltimosCiclos: json['falhas_ultimos_ciclos'] as int,
    ciclosConsiderados: json['ciclos_considerados'] as int,
  );

  final DateTime? proximoD5;
  final DateTime? proximoD0;

  /// Cêntimos: a parte do banco nas liquidações deste mês.
  final int comissaoMes;
  final int falhasUltimosCiclos;
  final int ciclosConsiderados;
}

/// Uma linha do B07: um ciclo de uma kixikila com clientes do banco.
class LinhaCicloBanco {
  const LinhaCicloBanco({
    required this.cicloId,
    required this.kixikilaId,
    required this.referencia,
    required this.numero,
    required this.dataInstrucao,
    required this.dataLiquidacao,
    required this.estado,
    required this.clientes,
    required this.valor,
    required this.creditadas,
    required this.emFalta,
    required this.excecoesAbertas,
  });

  factory LinhaCicloBanco.deJson(Map<String, dynamic> json) => LinhaCicloBanco(
    cicloId: json['ciclo_id'] as String,
    kixikilaId: json['kixikila_id'] as String,
    referencia: json['referencia'] as String,
    numero: json['numero'] as int,
    dataInstrucao: _data(json['data_instrucao']),
    dataLiquidacao: _data(json['data_liquidacao']),
    estado: json['estado'] as String,
    clientes: json['clientes'] as int,
    valor: json['valor'] as int,
    creditadas: json['creditadas'] as int,
    emFalta: json['em_falta'] as int,
    excecoesAbertas: json['excecoes_abertas'] as int,
  );

  final String cicloId;
  final String kixikilaId;
  final String referencia;
  final int numero;

  /// D−5: lote de cobrança.
  final DateTime dataInstrucao;

  /// D0: pagamento da cabeça.
  final DateTime dataLiquidacao;

  /// agendado | em_cobranca | reconciliado | suspenso | pago | fechado | cancelado
  final String estado;
  final int clientes;

  /// Cêntimos, a cobrar aos clientes deste banco.
  final int valor;
  final int creditadas;
  final int emFalta;
  final int excecoesAbertas;
}

/// B07.
class CiclosDoBanco {
  const CiclosDoBanco({required this.kpis, required this.ciclos});

  factory CiclosDoBanco.deJson(Map<String, dynamic> json) => CiclosDoBanco(
    kpis: KpisCiclos.deJson(json['kpis'] as Map<String, dynamic>),
    ciclos: _lista(json['ciclos'], LinhaCicloBanco.deJson),
  );

  final KpisCiclos kpis;
  final List<LinhaCicloBanco> ciclos;
}

/// O retorno do banco para uma instrução de débito.
class RetornoInstrucao {
  const RetornoInstrucao({required this.estado, this.motivo, this.em});

  factory RetornoInstrucao.deJson(Map<String, dynamic> json) =>
      RetornoInstrucao(
        estado: json['estado'] as String,
        motivo: json['motivo'] as String?,
        em: _dataOuNull(json['em']),
      );

  /// pendente | enviada | executada | recusada | revogada
  final String estado;

  /// Código do banco.
  final String? motivo;
  final DateTime? em;
}

class ExcecaoCurta {
  const ExcecaoCurta({
    required this.id,
    required this.tipo,
    required this.estado,
  });

  factory ExcecaoCurta.deJson(Map<String, dynamic> json) => ExcecaoCurta(
    id: json['id'] as String,
    tipo: json['tipo'] as String,
    estado: json['estado'] as String,
  );

  final String id;
  final String tipo;
  final String estado;
}

/// Uma linha do B08: a contribuição de um cliente do banco no ciclo.
class ContribuicaoCliente {
  const ContribuicaoCliente({
    required this.participacaoId,
    required this.cliente,
    required this.valor,
    required this.estado,
    required this.excecoes,
    this.contribuicaoId,
    this.referencia,
    this.retorno,
  });

  factory ContribuicaoCliente.deJson(Map<String, dynamic> json) =>
      ContribuicaoCliente(
        participacaoId: json['participacao_id'] as String,
        contribuicaoId: json['contribuicao_id'] as String?,
        cliente: json['cliente'] as String,
        referencia: json['referencia'] as String?,
        valor: json['valor'] as int,
        estado: json['estado'] as String,
        retorno: json['retorno'] == null
            ? null
            : RetornoInstrucao.deJson(json['retorno'] as Map<String, dynamic>),
        excecoes: _lista(json['excecoes'], ExcecaoCurta.deJson),
      );

  final String participacaoId;

  /// Null antes do D−5 (ainda sem contribuição gerada).
  final String? contribuicaoId;

  /// Só o nome (RNF-13).
  final String cliente;

  /// A referência da instrução de débito.
  final String? referencia;
  final int valor;

  /// por_gerar | pendente | creditada | falha
  final String estado;
  final RetornoInstrucao? retorno;
  final List<ExcecaoCurta> excecoes;

  /// Já há um incumprimento reportado por resolver: não se reporta outra vez.
  bool get incumprimentoReportado => excecoes.any(
    (e) => e.tipo == 'incumprimento_reportado' && e.estado != 'resolvida',
  );

  /// Regra 6.5: o supervisor reporta o incumprimento de uma contribuição já gerada.
  bool get podeReportar => contribuicaoId != null && !incumprimentoReportado;
}

/// B08.
class CicloDoBanco {
  const CicloDoBanco({required this.ciclo, required this.contribuicoes});

  factory CicloDoBanco.deJson(Map<String, dynamic> json) => CicloDoBanco(
    ciclo: LinhaCicloBanco.deJson(json['ciclo'] as Map<String, dynamic>),
    contribuicoes: _lista(json['contribuicoes'], ContribuicaoCliente.deJson),
  );

  final LinhaCicloBanco ciclo;
  final List<ContribuicaoCliente> contribuicoes;
}

/// Portal do banco: ciclos e incumprimentos (RF-BKO-02, regra 6.5). O banco vem do token.
class ServicoCiclosBanco {
  ServicoCiclosBanco(this._api);

  final ClienteApi _api;

  Future<CiclosDoBanco> ciclos() async =>
      CiclosDoBanco.deJson(await _api.obter('/banco/ciclos'));

  Future<CicloDoBanco> ciclo(String id) async =>
      CicloDoBanco.deJson(await _api.obter('/banco/ciclos/$id'));

  /// Só o supervisor. Repetir com a mesma [chave] devolve a mesma exceção (RNF-11).
  Future<ExcecaoDetalhe> reportarIncumprimento(
    String contribuicaoId, {
    required String chave,
  }) async => ExcecaoDetalhe.deJson(
    await _api.enviar(
      '/banco/contribuicoes/$contribuicaoId/incumprimento',
      chaveIdempotencia: chave,
    ),
  );
}

// --- O05, O06: lotes (RF-LIQ-04, RF-BKO-04) --------------------------------------------------

/// Tipos de lote com o rótulo do O05.
enum TipoLote {
  contribuicoes('Cobrança'),
  pagamentos('Pagamentos'),
  comissoes('Comissões aos bancos'),
  receita('Receita Kixi'),
  taxas('Taxas anuais');

  const TipoLote(this.rotulo);

  final String rotulo;

  static TipoLote? deValor(String valor) =>
      values.where((t) => t.name == valor).firstOrNull;
}

/// Estados de lote para os filtros do O05 (o rótulo do chip vem do `KixiEstadoChip`).
enum EstadoLote {
  gerado('gerado'),
  aprovado('aprovado'),
  enviado('enviado'),
  envioIncerto('envio_incerto'),
  concluido('concluido'),
  recusado('recusado'),
  rejeitado('rejeitado');

  const EstadoLote(this.valor);

  /// O valor na API.
  final String valor;
}

/// Lotes que tiram dinheiro do FLG: só se aprovam com o extrato do banco de custódia a
/// conferir com o razão (revisão S4).
const tiposComExtrato = {'pagamentos', 'comissoes', 'receita'};

class LoteResumo {
  const LoteResumo({
    required this.id,
    required this.bancoId,
    required this.banco,
    required this.tipo,
    required this.estado,
    required this.dataValor,
    required this.total,
    required this.registos,
    required this.geradoPor,
    required this.geradoEm,
    required this.porAprovar,
    required this.podeAprovar,
    this.geradoPorOperadorId,
    this.aprovadoPor,
    this.aprovadoEm,
    this.recusadoPor,
    this.recusadoEm,
    this.motivoRecusa,
    this.enviadoEm,
    this.erroEnvio,
  });

  factory LoteResumo.deJson(Map<String, dynamic> json) => LoteResumo(
    id: json['id'] as String,
    bancoId: json['banco_id'] as String,
    banco: json['banco'] as String,
    tipo: json['tipo'] as String,
    estado: json['estado'] as String,
    dataValor: _data(json['data_valor']),
    total: json['total'] as int,
    registos: json['registos'] as int,
    geradoPor: json['gerado_por'] as String,
    geradoPorOperadorId: json['gerado_por_operador_id'] as String?,
    geradoEm: _data(json['gerado_em']),
    porAprovar: json['por_aprovar'] as bool,
    podeAprovar: json['pode_aprovar'] as bool,
    aprovadoPor: json['aprovado_por'] as String?,
    aprovadoEm: _dataOuNull(json['aprovado_em']),
    recusadoPor: json['recusado_por'] as String?,
    recusadoEm: _dataOuNull(json['recusado_em']),
    motivoRecusa: json['motivo_recusa'] as String?,
    enviadoEm: _dataOuNull(json['enviado_em']),
    erroEnvio: json['erro_envio'] as String?,
  );

  final String id;

  /// O banco para onde vai o ficheiro.
  final String bancoId;
  final String banco;
  final String tipo;
  final String estado;
  final DateTime dataValor;

  /// Cêntimos.
  final int total;
  final int registos;

  /// `job:<nome>` ou `operador`.
  final String geradoPor;
  final String? geradoPorOperadorId;
  final DateTime geradoEm;
  final bool porAprovar;

  /// Por aprovar e não gerado por quem pede (quatro olhos).
  final bool podeAprovar;
  final String? aprovadoPor;
  final DateTime? aprovadoEm;
  final String? recusadoPor;
  final DateTime? recusadoEm;
  final String? motivoRecusa;
  final DateTime? enviadoEm;
  final String? erroEnvio;

  String get rotuloTipo => TipoLote.deValor(tipo)?.rotulo ?? tipo;

  /// Sai dinheiro do FLG: a aprovação exige o extrato a conferir.
  bool get precisaExtrato => tiposComExtrato.contains(tipo);

  /// "kixi-worker" para os jobs, "operador" para os gerados à mão.
  String get autor =>
      geradoPor.startsWith('job:') ? 'kixi-worker' : 'um operador';

  /// Sem o id inteiro no ecrã: "L-3F2A9C1B".
  String get codigo =>
      'L-${id.replaceAll('-', '').substring(0, 8).toUpperCase()}';
}

/// Uma instrução do lote (O06). A conta vem sempre mascarada.
class InstrucaoLinha {
  const InstrucaoLinha({
    required this.id,
    required this.referencia,
    required this.tipo,
    required this.finalidade,
    required this.valor,
    required this.destino,
    required this.estado,
    this.contaMascarada,
    this.bancoDestino,
    this.referenciaKixikila,
    this.cicloNumero,
    this.motivoRetorno,
    this.retornoEm,
    this.saldoRazao,
    this.confere,
  });

  factory InstrucaoLinha.deJson(Map<String, dynamic> json) => InstrucaoLinha(
    id: json['id'] as String,
    referencia: json['referencia'] as String,
    tipo: json['tipo'] as String,
    finalidade: json['finalidade'] as String,
    valor: json['valor'] as int,
    destino: json['destino'] as String,
    contaMascarada: json['conta_mascarada'] as String?,
    bancoDestino: json['banco_destino'] as String?,
    referenciaKixikila: json['referencia_kixikila'] as String?,
    cicloNumero: json['ciclo_numero'] as int?,
    estado: json['estado'] as String,
    motivoRetorno: json['motivo_retorno'] as String?,
    retornoEm: _dataOuNull(json['retorno_em']),
    saldoRazao: json['saldo_razao'] as int?,
    confere: json['confere'] as bool?,
  );

  final String id;
  final String referencia;

  /// debito | credito
  final String tipo;
  final String finalidade;
  final int valor;

  /// participante | banco | kixi
  final String destino;

  /// "0040 •••• 8901", para qualquer destino.
  final String? contaMascarada;

  /// O banco (nas comissões) ou "Kixi Capital".
  final String? bancoDestino;
  final String? referenciaKixikila;
  final int? cicloNumero;
  final String estado;
  final String? motivoRetorno;
  final DateTime? retornoEm;

  /// O que o razão deve a este destino (ou a contribuição).
  final int? saldoRazao;
  final bool? confere;

  /// Para quem vai: "0040 •••• 8901", "BAI · 0040 •••• 1234", "Kixi Capital · …".
  String get paraQuem {
    final quem = switch (destino) {
      'participante' => null,
      'banco' => bancoDestino ?? 'Banco',
      'kixi' => bancoDestino ?? 'Kixi Capital',
      _ => bancoDestino ?? destino,
    };
    final texto = [?quem, ?contaMascarada].join(' · ');
    return texto.isEmpty ? '—' : texto;
  }
}

class ComparacaoRazao {
  const ComparacaoRazao({
    required this.totalLote,
    required this.instrucoesQueConferem,
    required this.instrucoesQueNaoConferem,
    required this.confere,
  });

  factory ComparacaoRazao.deJson(Map<String, dynamic> json) => ComparacaoRazao(
    totalLote: json['total_lote'] as int,
    instrucoesQueConferem: json['instrucoes_que_conferem'] as int,
    instrucoesQueNaoConferem: json['instrucoes_que_nao_conferem'] as int,
    confere: json['confere'] as bool,
  );

  final int totalLote;
  final int instrucoesQueConferem;
  final int instrucoesQueNaoConferem;
  final bool confere;
}

/// O extrato da conta FLG do banco de custódia que conta para aprovar o lote (data igual
/// ou posterior à data-valor).
class ExtratoLote {
  const ExtratoLote({
    required this.data,
    required this.saldoFinal,
    required this.saldoRazao,
    required this.confere,
  });

  factory ExtratoLote.deJson(Map<String, dynamic> json) => ExtratoLote(
    data: _data(json['data']),
    saldoFinal: json['saldo_final'] as int,
    saldoRazao: json['saldo_razao'] as int,
    confere: json['confere'] as bool,
  );

  final DateTime data;

  /// Cêntimos, do banco de custódia.
  final int saldoFinal;

  /// O saldo do FLG no razão nessa data.
  final int saldoRazao;
  final bool confere;
}

/// O06.
class LoteDetalhe {
  const LoteDetalhe({
    required this.lote,
    required this.instrucoes,
    required this.razao,
    this.extrato,
  });

  factory LoteDetalhe.deJson(Map<String, dynamic> json) => LoteDetalhe(
    lote: LoteResumo.deJson(json['lote'] as Map<String, dynamic>),
    instrucoes: _lista(json['instrucoes'], InstrucaoLinha.deJson),
    razao: ComparacaoRazao.deJson(json['razao'] as Map<String, dynamic>),
    extrato: json['extrato'] == null
        ? null
        : ExtratoLote.deJson(json['extrato'] as Map<String, dynamic>),
  );

  final LoteResumo lote;
  final List<InstrucaoLinha> instrucoes;
  final ComparacaoRazao razao;

  /// Só nos lotes de pagamentos, comissões e receita; null sem extrato.
  final ExtratoLote? extrato;

  /// Sai dinheiro do FLG e o extrato falta ou não confere: a API recusa a aprovação.
  bool get extratoPorConferir =>
      lote.precisaExtrato && !(extrato?.confere ?? false);
}

// --- O01: painel (parcial) ---------------------------------------------------------------

class EstadoBalancete {
  const EstadoBalancete({
    required this.equilibrado,
    required this.total,
    required this.transacoesDesequilibradas,
    required this.contasComNaturezaErrada,
    required this.verificadoEm,
    this.flgConfere,
  });

  factory EstadoBalancete.deJson(Map<String, dynamic> json) => EstadoBalancete(
    equilibrado: json['equilibrado'] as bool,
    total: json['total'] as int,
    transacoesDesequilibradas: json['transacoes_desequilibradas'] as int,
    contasComNaturezaErrada: json['contas_com_natureza_errada'] as int,
    verificadoEm: _data(json['verificado_em']),
    flgConfere: json['flg_confere'] as bool?,
  );

  final bool equilibrado;
  final int total;
  final int transacoesDesequilibradas;
  final int contasComNaturezaErrada;

  /// A hora do último job de verificação.
  final DateTime verificadoEm;

  /// O FLG do razão contra o último extrato do banco de custódia; null sem extrato.
  final bool? flgConfere;
}

class PainelAdmin {
  const PainelAdmin({
    required this.lotesPorAprovar,
    required this.valorPorAprovar,
    required this.excecoesPorResolver,
    required this.excecoesPorTipo,
    required this.balancete,
    required this.cabecasPagasMes,
    required this.valorPagoMes,
    this.receitas,
    this.cabecasPorMes = const [],
  });

  factory PainelAdmin.deJson(Map<String, dynamic> json) => PainelAdmin(
    lotesPorAprovar: json['lotes_por_aprovar'] as int,
    valorPorAprovar: json['valor_por_aprovar'] as int,
    excecoesPorResolver: json['excecoes_por_resolver'] as int,
    excecoesPorTipo: {
      for (final e
          in (json['excecoes_por_tipo'] as Map<String, dynamic>).entries)
        e.key: e.value as int,
    },
    balancete: EstadoBalancete.deJson(
      json['balancete'] as Map<String, dynamic>,
    ),
    cabecasPagasMes: json['cabecas_pagas_mes'] as int,
    valorPagoMes: json['valor_pago_mes'] as int,
    receitas: json['receitas'] == null
        ? null
        : Receitas.deJson(json['receitas'] as Map<String, dynamic>),
    cabecasPorMes: _lista(
      json['cabecas_por_mes'] ?? const [],
      CabecasDoMes.deJson,
    ),
  );

  final int lotesPorAprovar;
  final int valorPorAprovar;
  final int excecoesPorResolver;
  final Map<String, int> excecoesPorTipo;
  final EstadoBalancete balancete;
  final int cabecasPagasMes;
  final int valorPagoMes;

  /// RF-BKO-05: o mês atual e o anterior, com o IVA à parte.
  final Receitas? receitas;

  /// As cabeças pagas nos últimos 6 meses, do mais antigo ao atual.
  final List<CabecasDoMes> cabecasPorMes;
}

/// "2026-10" → DateTime(2026, 10).
DateTime _mes(Object? valor) {
  final partes = (valor! as String).split('-');
  return DateTime(int.parse(partes[0]), int.parse(partes[1]));
}

/// O que a Kixi reconheceu no mês, pelo razão (RF-BKO-05). Cêntimos, sem o IVA.
class ReceitasDoMes {
  const ReceitasDoMes({
    required this.mes,
    required this.comissoesLiquidas,
    required this.ivaComissoes,
    required this.taxasLiquidas,
    required this.ivaTaxas,
  });

  factory ReceitasDoMes.deJson(Map<String, dynamic> json) => ReceitasDoMes(
    mes: _mes(json['mes']),
    comissoesLiquidas: json['comissoes_liquidas'] as int,
    ivaComissoes: json['iva_comissoes'] as int,
    taxasLiquidas: json['taxas_liquidas'] as int,
    ivaTaxas: json['iva_taxas'] as int,
  );

  final DateTime mes;

  /// Receita Kixi — comissões, sem o IVA.
  final int comissoesLiquidas;
  final int ivaComissoes;

  /// Receita Kixi — taxa anual, sem o IVA.
  final int taxasLiquidas;
  final int ivaTaxas;

  int get totalLiquido => comissoesLiquidas + taxasLiquidas;
  int get totalIva => ivaComissoes + ivaTaxas;
}

class Receitas {
  const Receitas({required this.mesAtual, required this.mesAnterior});

  factory Receitas.deJson(Map<String, dynamic> json) => Receitas(
    mesAtual: ReceitasDoMes.deJson(json['mes_atual'] as Map<String, dynamic>),
    mesAnterior: ReceitasDoMes.deJson(
      json['mes_anterior'] as Map<String, dynamic>,
    ),
  );

  final ReceitasDoMes mesAtual;
  final ReceitasDoMes mesAnterior;
}

class CabecasDoMes {
  const CabecasDoMes({
    required this.mes,
    required this.cabecasPagas,
    required this.valorPago,
  });

  factory CabecasDoMes.deJson(Map<String, dynamic> json) => CabecasDoMes(
    mes: _mes(json['mes']),
    cabecasPagas: json['cabecas_pagas'] as int,
    valorPago: json['valor_pago'] as int,
  );

  final DateTime mes;
  final int cabecasPagas;

  /// Cêntimos.
  final int valorPago;
}

// --- O08: balancete (RF-RAZ-04/05) -------------------------------------------------------

/// Natureza e rótulo de cada tipo de conta do razão (`razao/domain.py`).
const contasDoRazao = {
  'flg_custodia': ('FLG — custódia', 'Ativo'),
  'operacional_kixi': ('Conta operacional Kixi', 'Ativo'),
  'a_receber_banco': ('A receber do banco', 'Ativo'),
  'kixikila_em_liquidacao': ('Kixikila em liquidação', 'Passivo transitório'),
  'a_pagar_participante': ('A pagar a participante', 'Passivo'),
  'comissao_a_pagar_banco': ('Comissão a pagar ao banco', 'Passivo'),
  'iva_a_pagar': ('IVA a pagar', 'Passivo'),
  'receita_comissoes': ('Receita Kixi — comissões', 'Receita'),
  'receita_taxa_anual': ('Receita Kixi — taxa anual', 'Receita'),
};

class LinhaBalancete {
  const LinhaBalancete({
    required this.codigo,
    required this.tipo,
    required this.saldo,
    required this.naturezaCerta,
    this.dono,
  });

  factory LinhaBalancete.deJson(Map<String, dynamic> json) => LinhaBalancete(
    codigo: json['codigo'] as String,
    tipo: json['tipo'] as String,
    dono: json['dono'] as String?,
    saldo: json['saldo'] as int,
    naturezaCerta: json['natureza_certa'] as bool,
  );

  /// ex.: `comissao_a_pagar_banco:<id do banco>`.
  final String codigo;
  final String tipo;

  /// Id da kixikila, do utilizador ou do banco.
  final String? dono;

  /// Cêntimos; débito > 0, crédito < 0.
  final int saldo;
  final bool naturezaCerta;

  String get rotulo => contasDoRazao[tipo]?.$1 ?? tipo;
  String get natureza => contasDoRazao[tipo]?.$2 ?? '—';
}

class KixikilaEmLiquidacao {
  const KixikilaEmLiquidacao({
    required this.kixikilaId,
    required this.saldo,
    this.referencia,
    this.estado,
  });

  factory KixikilaEmLiquidacao.deJson(Map<String, dynamic> json) =>
      KixikilaEmLiquidacao(
        kixikilaId: json['kixikila_id'] as String,
        referencia: json['referencia'] as String?,
        estado: json['estado'] as String?,
        saldo: json['saldo'] as int,
      );

  final String kixikilaId;
  final String? referencia;
  final String? estado;
  final int saldo;
}

class VerificacaoBalancete {
  const VerificacaoBalancete({
    required this.codigo,
    required this.detalhe,
    this.ok,
  });

  factory VerificacaoBalancete.deJson(Map<String, dynamic> json) =>
      VerificacaoBalancete(
        codigo: json['codigo'] as String,
        ok: json['ok'] as bool?,
        detalhe: json['detalhe'] as String,
      );

  final String codigo;

  /// Null: por verificar (a confirmar).
  final bool? ok;
  final String detalhe;
}

class Balancete {
  const Balancete({
    required this.data,
    required this.contas,
    required this.total,
    required this.kixikilasEmLiquidacao,
    required this.verificacoes,
    required this.equilibrado,
  });

  factory Balancete.deJson(Map<String, dynamic> json) => Balancete(
    data: _data(json['data']),
    contas: _lista(json['contas'], LinhaBalancete.deJson),
    total: json['total'] as int,
    kixikilasEmLiquidacao: _lista(
      json['kixikilas_em_liquidacao'],
      KixikilaEmLiquidacao.deJson,
    ),
    verificacoes: _lista(json['verificacoes'], VerificacaoBalancete.deJson),
    equilibrado: json['equilibrado'] as bool,
  );

  final DateTime data;
  final List<LinhaBalancete> contas;

  /// Tem de ser zero.
  final int total;
  final List<KixikilaEmLiquidacao> kixikilasEmLiquidacao;
  final List<VerificacaoBalancete> verificacoes;
  final bool equilibrado;

  /// Soma dos saldos devedores (> 0), para o rodapé "Débitos = créditos".
  int get totalDevedor =>
      contas.where((c) => c.saldo > 0).fold(0, (soma, c) => soma + c.saldo);

  /// Soma dos saldos credores, em valor absoluto.
  int get totalCredor =>
      contas.where((c) => c.saldo < 0).fold(0, (soma, c) => soma - c.saldo);
}

/// Backoffice: painel, lotes, exceções e balancete (RF-LIQ, RF-BKO-04, RF-RAZ-04/05).
class ServicoLiquidacao {
  ServicoLiquidacao(this._api);

  final ClienteApi _api;

  Future<PainelAdmin> painel() async =>
      PainelAdmin.deJson(await _api.obter('/admin/painel'));

  Future<List<LoteResumo>> lotes({EstadoLote? estado, TipoLote? tipo}) async {
    final lista = await _api.obter<List<dynamic>>(
      '/admin/lotes',
      query: {'estado': ?estado?.valor, 'tipo': ?tipo?.name},
    );
    return _lista(lista, LoteResumo.deJson);
  }

  Future<LoteDetalhe> lote(String id) async =>
      LoteDetalhe.deJson(await _api.obter('/admin/lotes/$id'));

  /// RF-LIQ-04, TC-12: com um TOTP novo. Repetir com a mesma [chave] devolve o lote.
  Future<LoteDetalhe> aprovarLote(
    String id, {
    required String codigoTotp,
    required String chave,
  }) async => LoteDetalhe.deJson(
    await _api.enviar(
      '/admin/lotes/$id/aprovar',
      corpo: {'codigo_totp': codigoTotp},
      chaveIdempotencia: chave,
    ),
  );

  Future<LoteDetalhe> recusarLote(
    String id, {
    required String motivo,
    required String chave,
  }) async => LoteDetalhe.deJson(
    await _api.enviar(
      '/admin/lotes/$id/recusar',
      corpo: {'motivo': motivo},
      chaveIdempotencia: chave,
    ),
  );

  /// [estado]: aberta | escalada | resolvida | por_resolver (por omissão na API).
  Future<List<ExcecaoResumo>> excecoes({String? estado, String? tipo}) async {
    final lista = await _api.obter<List<dynamic>>(
      '/admin/excecoes',
      query: {'estado': ?estado, 'tipo': ?tipo},
    );
    return _lista(lista, ExcecaoResumo.deJson);
  }

  Future<ExcecaoDetalhe> excecao(String id) async =>
      ExcecaoDetalhe.deJson(await _api.obter('/admin/excecoes/$id'));

  /// Repetir com a mesma [chave] devolve a exceção (RNF-11).
  Future<ExcecaoDetalhe> escalarExcecao(
    String id, {
    required String nota,
    required String chave,
  }) async => ExcecaoDetalhe.deJson(
    await _api.enviar(
      '/admin/excecoes/$id/escalar',
      corpo: {'nota': nota},
      chaveIdempotencia: chave,
    ),
  );

  /// Não lança dinheiro: só um retorno do banco credita uma contribuição. Num
  /// `envio_incerto`, [decisao] é obrigatória (`nao_chegou` | `chegou`).
  Future<ExcecaoDetalhe> resolverExcecao(
    String id, {
    required String nota,
    required String chave,
    String? decisao,
  }) async => ExcecaoDetalhe.deJson(
    await _api.enviar(
      '/admin/excecoes/$id/resolver',
      corpo: {'nota': nota, 'decisao': ?decisao},
      chaveIdempotencia: chave,
    ),
  );

  /// Saldos no fim do dia [data] (por omissão, hoje).
  Future<Balancete> balancete({DateTime? data}) async => Balancete.deJson(
    await _api.obter(
      '/admin/razao/balancete',
      query: {if (data != null) 'data': _iso(data)},
    ),
  );
}
