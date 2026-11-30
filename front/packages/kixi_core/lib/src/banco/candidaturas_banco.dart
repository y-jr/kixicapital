import '../api/cliente_api.dart';
import '../mercado/mercado.dart';

DateTime _data(Object? valor) => DateTime.parse(valor! as String);

/// Uma candidatura na fila do banco (B05). Só o nome do cliente (RNF-13).
class CandidaturaNaFila {
  const CandidaturaNaFila({
    required this.id,
    required this.cliente,
    required this.salarioValidado,
    required this.kixikilaId,
    required this.referencia,
    required this.bancoCriador,
    required this.nivel,
    required this.meses,
    required this.contribuicaoMensal,
    required this.compromissoGlobal,
    required this.limite,
    required this.prazo,
    required this.estado,
    this.motivoCodigo,
    this.decididoEm,
  });

  factory CandidaturaNaFila.deJson(Map<String, dynamic> json) =>
      CandidaturaNaFila(
        id: json['id'] as String,
        cliente: json['cliente'] as String,
        salarioValidado: json['salario_validado'] as int?,
        kixikilaId: json['kixikila_id'] as String,
        referencia: json['referencia'] as String,
        bancoCriador: json['banco_criador'] as String,
        nivel: NivelMercado.deValor(json['nivel'] as String),
        meses: json['meses'] as int,
        contribuicaoMensal: json['contribuicao_mensal'] as int,
        compromissoGlobal: json['compromisso_global'] as int,
        limite: json['limite'] as int?,
        prazo: _data(json['prazo']),
        estado: json['estado'] as String,
        motivoCodigo: json['motivo_codigo'] as String?,
        decididoEm: json['decidido_em'] == null
            ? null
            : _data(json['decidido_em']),
      );

  final String id;
  final String cliente;
  final int? salarioValidado;
  final String kixikilaId;
  final String referencia;
  final String bancoCriador;
  final NivelMercado nivel;
  final int meses;
  final int contribuicaoMensal;

  /// G da regra 6.3, em todos os bancos e já com esta candidatura (só o total).
  final int compromissoGlobal;

  /// L(nível) × S; null sem salário em vigor.
  final int? limite;
  final DateTime prazo;
  final String estado;
  final String? motivoCodigo;
  final DateTime? decididoEm;

  bool get pendente => estado == 'em_analise';
}

/// Motivos do B06, pela ordem do mockup (a lista oficial está por confirmar).
enum MotivoRejeicao {
  capacidadeInsuficiente('capacidade_insuficiente', 'Capacidade insuficiente'),
  situacaoDeCredito('situacao_de_credito', 'Situação de crédito'),
  dadosInconsistentes('dados_inconsistentes', 'Dados inconsistentes'),
  outro('outro', 'Outro');

  const MotivoRejeicao(this.codigo, this.rotulo);

  final String codigo;
  final String rotulo;
}

/// Um prazo a terminar no painel (B02).
class PrazoPainel {
  const PrazoPainel({
    required this.tipo,
    required this.id,
    required this.cliente,
    required this.referencia,
    required this.pedidoEm,
    required this.prazo,
  });

  factory PrazoPainel.deJson(Map<String, dynamic> json) => PrazoPainel(
    tipo: json['tipo'] as String,
    id: json['id'] as String,
    cliente: json['cliente'] as String,
    referencia: json['referencia'] as String?,
    pedidoEm: _data(json['pedido_em']),
    prazo: _data(json['prazo']),
  );

  /// validacao | candidatura
  final String tipo;
  final String id;
  final String cliente;
  final String? referencia;
  final DateTime pedidoEm;
  final DateTime prazo;
}

/// B02 · painel do banco (as contribuições e o próximo ciclo são do S4).
class PainelBanco {
  const PainelBanco({
    required this.validacoesPendentes,
    required this.candidaturasPendentes,
    required this.clientesAtivos,
    required this.prazos,
  });

  factory PainelBanco.deJson(Map<String, dynamic> json) => PainelBanco(
    validacoesPendentes: json['validacoes_pendentes'] as int,
    candidaturasPendentes: json['candidaturas_pendentes'] as int,
    clientesAtivos: json['clientes_ativos'] as int,
    prazos: [
      for (final p in json['prazos'] as List)
        PrazoPainel.deJson(p as Map<String, dynamic>),
    ],
  );

  final int validacoesPendentes;
  final int candidaturasPendentes;
  final int clientesAtivos;
  final List<PrazoPainel> prazos;
}

/// Portal do banco: candidaturas e painel (RF-BKO-01, RF-CAN-04).
class ServicoCandidaturasBanco {
  ServicoCandidaturasBanco(this._api);

  final ClienteApi _api;

  Future<List<CandidaturaNaFila>> fila({bool decididas = false}) async {
    final lista = await _api.obter<List<dynamic>>(
      '/banco/candidaturas',
      query: {'filtro': decididas ? 'decididas' : 'pendentes'},
    );
    return [
      for (final c in lista)
        CandidaturaNaFila.deJson(c as Map<String, dynamic>),
    ];
  }

  Future<CandidaturaNaFila> aprovar(String id) async =>
      CandidaturaNaFila.deJson(
        await _api.enviar(
          '/banco/candidaturas/$id/decisao',
          corpo: {'aprovado': true},
        ),
      );

  /// B06: o motivo é obrigatório; a mensagem aparece na app do cliente.
  Future<CandidaturaNaFila> rejeitar(
    String id,
    MotivoRejeicao motivo,
    String mensagem,
  ) async => CandidaturaNaFila.deJson(
    await _api.enviar(
      '/banco/candidaturas/$id/decisao',
      corpo: {
        'aprovado': false,
        'motivo_codigo': motivo.codigo,
        'mensagem': mensagem,
      },
    ),
  );

  Future<PainelBanco> painel() async =>
      PainelBanco.deJson(await _api.obter('/banco/painel'));
}
