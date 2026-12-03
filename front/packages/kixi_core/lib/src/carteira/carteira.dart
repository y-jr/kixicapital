import '../api/cliente_api.dart';
import '../mercado/mercado.dart';

DateTime _data(Object? valor) => DateTime.parse(valor! as String);

DateTime? _dataOuNull(Object? valor) =>
    valor == null ? null : DateTime.parse(valor as String);

/// Um débito, recebimento ou taxa por vir (ecrãs 11 e 20).
class Proximo {
  const Proximo({
    required this.tipo,
    required this.data,
    required this.valor,
    required this.condicional,
    this.referencia,
    this.kixikilaId,
    this.ciclo,
    this.ciclos,
    this.posicao,
  });

  factory Proximo.deJson(Map<String, dynamic> json) => Proximo(
    tipo: json['tipo'] as String,
    data: _data(json['data']),
    valor: json['valor'] as int,
    referencia: json['referencia'] as String?,
    kixikilaId: json['kixikila_id'] as String?,
    ciclo: json['ciclo'] as int?,
    ciclos: json['ciclos'] as int?,
    posicao: json['posicao'] as int?,
    condicional: json['condicional'] as bool? ?? false,
  );

  static Proximo? deJsonOuNull(Object? json) =>
      json == null ? null : Proximo.deJson(json as Map<String, dynamic>);

  /// debito | recebimento | taxa
  final String tipo;

  /// Débito: o D−5 (o dia em que o banco debita); recebimento: o D0; taxa: o vencimento.
  final DateTime data;

  /// Cêntimos; no recebimento, já sem a comissão.
  final int valor;
  final String? referencia;
  final String? kixikilaId;
  final int? ciclo;
  final int? ciclos;
  final int? posicao;

  /// "Se o mandato for assinado" (ecrã 20).
  final bool condicional;
}

/// GET /me/carteira (ecrãs 11 e 20, RF-CAR-01, RF-CAR-03).
class Carteira {
  const Carteira({
    required this.comprometidoMes,
    required this.reservadoEmAnalise,
    required this.salarioValidado,
    required this.capacidadeDisponivel,
    required this.disponivelPorNivel,
    required this.totalContribuido,
    required this.totalRecebido,
    this.proximoDebito,
    this.proximoRecebimento,
  });

  factory Carteira.deJson(Map<String, dynamic> json) => Carteira(
    comprometidoMes: json['comprometido_mes'] as int,
    reservadoEmAnalise: json['reservado_em_analise'] as int,
    salarioValidado: json['salario_validado'] as int,
    capacidadeDisponivel: json['capacidade_disponivel'] as int,
    disponivelPorNivel: {
      for (final e
          in ((json['disponivel_por_nivel'] as Map<String, dynamic>?) ??
                  const {})
              .entries)
        NivelMercado.deValor(e.key): e.value as int,
    },
    totalContribuido: json['total_contribuido'] as int,
    totalRecebido: json['total_recebido'] as int,
    proximoDebito: Proximo.deJsonOuNull(json['proximo_debito']),
    proximoRecebimento: Proximo.deJsonOuNull(json['proximo_recebimento']),
  );

  /// Cêntimos.
  final int comprometidoMes;
  final int reservadoEmAnalise;
  final int salarioValidado;

  /// Regra 6.3: o que ainda cabe por mês (RF-CAR-01).
  final int capacidadeDisponivel;
  final Map<NivelMercado, int> disponivelPorNivel;
  final int totalContribuido;
  final int totalRecebido;
  final Proximo? proximoDebito;
  final Proximo? proximoRecebimento;
}

/// Filtros dos movimentos (ecrã 20).
enum TipoMovimento {
  todos('Todos'),
  contribuicoes('Contribuições'),
  recebimentos('Recebimentos'),
  taxas('Taxa anual');

  const TipoMovimento(this.rotulo);

  final String rotulo;
}

/// Um movimento já confirmado (RF-CAR-02).
class Movimento {
  const Movimento({
    required this.id,
    required this.tipo,
    required this.data,
    required this.valor,
    required this.descricao,
    this.referencia,
    this.kixikilaId,
    this.banco,
    this.ciclo,
    this.ciclos,
    this.cabeca,
    this.comissao,
  });

  factory Movimento.deJson(Map<String, dynamic> json) => Movimento(
    id: json['id'] as String,
    tipo: json['tipo'] as String,
    data: _data(json['data']),
    valor: json['valor'] as int,
    descricao: json['descricao'] as String,
    referencia: json['referencia'] as String?,
    kixikilaId: json['kixikila_id'] as String?,
    banco: json['banco'] as String?,
    ciclo: json['ciclo'] as int?,
    ciclos: json['ciclos'] as int?,
    cabeca: json['cabeca'] as int?,
    comissao: json['comissao'] as int?,
  );

  final String id;

  /// contribuicao | recebimento | taxa
  final String tipo;
  final DateTime data;

  /// Cêntimos: negativo sai da conta, positivo entra.
  final int valor;
  final String descricao;
  final String? referencia;
  final String? kixikilaId;
  final String? banco;
  final int? ciclo;
  final int? ciclos;

  /// No recebimento: a cabeça e a comissão descontada.
  final int? cabeca;
  final int? comissao;
}

class PaginaMovimentos {
  const PaginaMovimentos({
    required this.itens,
    required this.proximos,
    this.proximoCursor,
  });

  factory PaginaMovimentos.deJson(Map<String, dynamic> json) =>
      PaginaMovimentos(
        itens: [
          for (final m in json['itens'] as List)
            Movimento.deJson(m as Map<String, dynamic>),
        ],
        proximoCursor: json['proximo_cursor'] as String?,
        proximos: [
          for (final p in (json['proximos'] as List?) ?? const [])
            Proximo.deJson(p as Map<String, dynamic>),
        ],
      );

  final List<Movimento> itens;

  /// Null: não há mais.
  final String? proximoCursor;

  /// Só na primeira página.
  final List<Proximo> proximos;
}

/// Comprovativo da taxa anual (RF-FAT-02). Não é a fatura certificada (fora do MVP).
class ComprovativoTaxa {
  const ComprovativoTaxa({
    required this.id,
    required this.ano,
    required this.valor,
    required this.base,
    required this.iva,
    required this.estado,
    required this.venceEm,
    required this.tentativas,
    this.pagaEm,
    this.referencia,
    this.contaMascarada,
  });

  factory ComprovativoTaxa.deJson(Map<String, dynamic> json) =>
      ComprovativoTaxa(
        id: json['id'] as String,
        ano: json['ano'] as int,
        valor: json['valor'] as int,
        base: json['base'] as int,
        iva: json['iva'] as int,
        estado: json['estado'] as String,
        venceEm: _data(json['vence_em']),
        pagaEm: _dataOuNull(json['paga_em']),
        referencia: json['referencia'] as String?,
        contaMascarada: json['conta_mascarada'] as String?,
        tentativas: json['tentativas'] as int,
      );

  final String id;
  final int ano;

  /// Cêntimos, com o IVA incluído.
  final int valor;

  /// Sem o IVA.
  final int base;
  final int iva;

  /// pendente | paga | falhou | em_atraso
  final String estado;

  /// Aniversário da primeira ativação.
  final DateTime venceEm;
  final DateTime? pagaEm;

  /// A referência do débito no banco (última tentativa).
  final String? referencia;
  final String? contaMascarada;
  final int tentativas;
}

/// Carteira, movimentos e comprovativos da taxa anual do próprio participante.
class ServicoCarteira {
  ServicoCarteira(this._api);

  final ClienteApi _api;

  Future<Carteira> carteira() async =>
      Carteira.deJson(await _api.obter('/me/carteira'));

  Future<PaginaMovimentos> movimentos({
    TipoMovimento tipo = TipoMovimento.todos,
    String? cursor,
  }) async => PaginaMovimentos.deJson(
    await _api.obter(
      '/me/movimentos',
      query: {'tipo': tipo.name, 'cursor': ?cursor},
    ),
  );

  Future<List<ComprovativoTaxa>> taxas() async {
    final lista = await _api.obter<List<dynamic>>('/me/taxas');
    return [
      for (final t in lista) ComprovativoTaxa.deJson(t as Map<String, dynamic>),
    ];
  }
}
