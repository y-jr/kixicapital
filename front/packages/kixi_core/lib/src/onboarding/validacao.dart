import '../api/cliente_api.dart';

DateTime? _data(Object? valor) =>
    valor == null ? null : DateTime.parse(valor as String);

/// Estado da validação bancária (RF-ONB-05).
enum EstadoValidacao {
  pendente,
  aprovada,
  rejeitada,
  expirada;

  static EstadoValidacao deValor(String valor) =>
      values.firstWhere((e) => e.name == valor, orElse: () => pendente);
}

/// A validação vista pelo participante (mockups 06 e 16).
class ValidacaoDoPerfil {
  const ValidacaoDoPerfil({
    required this.estado,
    required this.bancoNome,
    required this.pedidoEm,
    required this.prazoDecisao,
    this.decididoEm,
    this.salarioValidado,
    this.expiraEm,
    this.motivo,
  });

  factory ValidacaoDoPerfil.deJson(Map<String, dynamic> json) =>
      ValidacaoDoPerfil(
        estado: EstadoValidacao.deValor(json['estado'] as String),
        bancoNome: json['banco_nome'] as String,
        pedidoEm: _data(json['pedido_em'])!,
        prazoDecisao: _data(json['prazo_decisao'])!,
        decididoEm: _data(json['decidido_em']),
        salarioValidado: json['salario_validado'] as int?,
        expiraEm: _data(json['expira_em']),
        motivo: json['motivo'] as String?,
      );

  final EstadoValidacao estado;
  final String bancoNome;
  final DateTime pedidoEm;
  final DateTime prazoDecisao;
  final DateTime? decididoEm;
  final int? salarioValidado;
  final DateTime? expiraEm;
  final String? motivo;
}

class Perfil {
  const Perfil({
    required this.id,
    required this.nomeCompleto,
    required this.email,
    required this.emailVerificado,
    required this.telefone,
    this.contaMascarada,
    this.validacao,
  });

  factory Perfil.deJson(Map<String, dynamic> json) => Perfil(
    id: json['id'] as String,
    nomeCompleto: json['nome_completo'] as String,
    email: json['email'] as String,
    emailVerificado: json['email_verificado'] as bool,
    telefone: json['telefone'] as String,
    contaMascarada: json['conta_mascarada'] as String?,
    validacao: json['validacao'] == null
        ? null
        : ValidacaoDoPerfil.deJson(json['validacao'] as Map<String, dynamic>),
  );

  final String id;
  final String nomeCompleto;
  final String email;
  final bool emailVerificado;
  final String telefone;
  final String? contaMascarada;
  final ValidacaoDoPerfil? validacao;

  /// Só depois de validado o participante se pode candidatar (mockup 06).
  bool get validado => validacao?.estado == EstadoValidacao.aprovada;
}

/// Linha da fila do banco (mockup B03). BI e conta já vêm mascarados da API.
class ValidacaoNaFila {
  const ValidacaoNaFila({
    required this.id,
    required this.cliente,
    required this.biMascarado,
    required this.contaMascarada,
    required this.pedidoEm,
    required this.prazoDecisao,
    required this.estado,
    this.salarioValidado,
  });

  factory ValidacaoNaFila.deJson(Map<String, dynamic> json) => ValidacaoNaFila(
    id: json['id'] as String,
    cliente: json['cliente'] as String,
    biMascarado: json['bi_mascarado'] as String,
    contaMascarada: json['conta_mascarada'] as String,
    pedidoEm: _data(json['pedido_em'])!,
    prazoDecisao: _data(json['prazo_decisao'])!,
    estado: EstadoValidacao.deValor(json['estado'] as String),
    salarioValidado: json['salario_validado'] as int?,
  );

  final String id;
  final String cliente;
  final String biMascarado;
  final String contaMascarada;
  final DateTime pedidoEm;
  final DateTime prazoDecisao;
  final EstadoValidacao estado;
  final int? salarioValidado;
}

/// Dados do cliente no B04. Em claro só enquanto o pedido está pendente ([completos]);
/// sem e-mail nem telefone (minimização, Lei 22/11).
class DadosCliente {
  const DadosCliente({
    required this.nomeCompleto,
    required this.bilheteIdentidade,
    required this.numeroConta,
    required this.completos,
    this.dataNascimento,
    this.nif,
  });

  factory DadosCliente.deJson(Map<String, dynamic> json) => DadosCliente(
    nomeCompleto: json['nome_completo'] as String,
    bilheteIdentidade: json['bilhete_identidade'] as String,
    numeroConta: json['numero_conta'] as String,
    completos: json['completos'] as bool,
    dataNascimento: _data(json['data_nascimento']),
    nif: json['nif'] as String?,
  );

  final String nomeCompleto;
  final String bilheteIdentidade;
  final String numeroConta;
  final bool completos;
  final DateTime? dataNascimento;
  final String? nif;
}

/// Detalhe da validação (mockup B04): dados completos, só para o banco do cliente.
class ValidacaoDetalhe {
  const ValidacaoDetalhe({
    required this.id,
    required this.estado,
    required this.pedidoEm,
    required this.prazoDecisao,
    required this.cliente,
    required this.limitesPorNivel,
    required this.validadeMeses,
    this.salarioValidado,
    this.titularidadeConfirmada,
    this.creditoRegular,
    this.motivo,
    this.decididoEm,
    this.expiraEm,
  });

  factory ValidacaoDetalhe.deJson(Map<String, dynamic> json) =>
      ValidacaoDetalhe(
        id: json['id'] as String,
        estado: EstadoValidacao.deValor(json['estado'] as String),
        pedidoEm: _data(json['pedido_em'])!,
        prazoDecisao: _data(json['prazo_decisao'])!,
        cliente: DadosCliente.deJson(json['cliente'] as Map<String, dynamic>),
        limitesPorNivel: (json['limites_por_nivel'] as Map<String, dynamic>)
            .map((nivel, limite) => MapEntry(nivel, limite as String)),
        validadeMeses: json['validade_meses'] as int,
        salarioValidado: json['salario_validado'] as int?,
        titularidadeConfirmada: json['titularidade_confirmada'] as bool?,
        creditoRegular: json['credito_regular'] as bool?,
        motivo: json['motivo'] as String?,
        decididoEm: _data(json['decidido_em']),
        expiraEm: _data(json['expira_em']),
      );

  final String id;
  final EstadoValidacao estado;
  final DateTime pedidoEm;
  final DateTime prazoDecisao;
  final DadosCliente cliente;

  /// Nível de mercado -> limite em texto decimal ("0.30"), dos parâmetros (regra 8).
  final Map<String, String> limitesPorNivel;
  final int validadeMeses;
  final int? salarioValidado;
  final bool? titularidadeConfirmada;
  final bool? creditoRegular;
  final String? motivo;
  final DateTime? decididoEm;
  final DateTime? expiraEm;
}

/// Perfil do participante e portal do banco (RF-ONB, RF-BKO-01).
class ServicoValidacao {
  ServicoValidacao(this._api);

  final ClienteApi _api;

  Future<Perfil> perfil() async => Perfil.deJson(await _api.obter('/me'));

  Future<List<ValidacaoNaFila>> fila({EstadoValidacao? estado}) async {
    final lista = await _api.obter<List<dynamic>>(
      '/banco/validacoes',
      query: {if (estado != null) 'estado': estado.name},
    );
    return [
      for (final v in lista) ValidacaoNaFila.deJson(v as Map<String, dynamic>),
    ];
  }

  /// Fica registado na auditoria do lado da API (mockup B04).
  Future<ValidacaoDetalhe> detalhe(String id) async =>
      ValidacaoDetalhe.deJson(await _api.obter('/banco/validacoes/$id'));

  Future<void> aprovar(
    String id, {
    required int salarioCentimos,
    required bool titularidadeConfirmada,
    required bool creditoRegular,
  }) => _api.enviar<void>(
    '/banco/validacoes/$id/decisao',
    corpo: {
      'aprovado': true,
      'salario_mensal_liquido': salarioCentimos,
      'titularidade_confirmada': titularidadeConfirmada,
      'credito_regular': creditoRegular,
    },
  );

  Future<void> rejeitar(String id, String motivo) => _api.enviar<void>(
    '/banco/validacoes/$id/decisao',
    corpo: {'aprovado': false, 'motivo': motivo},
  );

  Future<void> pedirRevalidacao(String id) =>
      _api.enviar<void>('/banco/validacoes/$id/revalidar');
}
