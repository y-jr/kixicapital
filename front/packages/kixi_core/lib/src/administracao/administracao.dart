import '../api/cliente_api.dart';

// --- Parâmetros versionados (O10, RF-BKO-03) ------------------------------------------------

class PessoaRef {
  const PessoaRef({required this.id, this.nome});

  static PessoaRef? deJson(Object? json) {
    if (json is! Map<String, dynamic>) return null;
    return PessoaRef(id: json['id'] as String, nome: json['nome'] as String?);
  }

  final String id;
  final String? nome;
}

/// Uma versão de um grupo de parâmetros. `valores` como vêm da API: decimais em texto
/// ("0.01"), cêntimos inteiros, faixas `[mínimo, máximo]` por nível.
class VersaoParametros {
  const VersaoParametros({
    required this.id,
    required this.chave,
    required this.versao,
    required this.vigenteDesde,
    required this.valores,
    required this.justificacao,
    this.propostoPor,
    this.aprovadoPor,
  });

  factory VersaoParametros.deJson(Map<String, dynamic> json) =>
      VersaoParametros(
        id: json['id'] as String?,
        chave: json['chave'] as String,
        versao: json['versao'] as int,
        vigenteDesde: json['vigente_desde'] == null
            ? null
            : DateTime.parse(json['vigente_desde'] as String),
        valores: Map<String, Object?>.from(json['valores'] as Map),
        justificacao: json['justificacao'] as String? ?? '',
        propostoPor: PessoaRef.deJson(json['proposto_por']),
        aprovadoPor: PessoaRef.deJson(json['aprovado_por']),
      );

  final String? id;
  final String chave;
  final int versao;
  final DateTime? vigenteDesde;
  final Map<String, Object?> valores;
  final String justificacao;
  final PessoaRef? propostoPor;
  final PessoaRef? aprovadoPor;
}

class PropostaParametros {
  const PropostaParametros({
    required this.versao,
    required this.criadoEm,
    required this.alteracoes,
  });

  factory PropostaParametros.deJson(Map<String, dynamic> json) =>
      PropostaParametros(
        versao: VersaoParametros.deJson(json['versao'] as Map<String, dynamic>),
        criadoEm: DateTime.parse(json['criado_em'] as String),
        alteracoes: [
          for (final a in json['alteracoes'] as List<dynamic>)
            (
              campo: (a as Map<String, dynamic>)['campo'] as String,
              atual: a['atual'],
              proposto: a['proposto'],
            ),
        ],
      );

  final VersaoParametros versao;
  final DateTime criadoEm;
  final List<({String campo, Object? atual, Object? proposto})> alteracoes;
}

class EstadoParametros {
  const EstadoParametros({
    required this.campos,
    required this.emVigor,
    required this.agendadas,
    required this.propostas,
  });

  factory EstadoParametros.deJson(Map<String, dynamic> json) =>
      EstadoParametros(
        campos: {
          for (final e in (json['campos'] as Map<String, dynamic>).entries)
            e.key: [for (final c in e.value as List<dynamic>) c as String],
        },
        emVigor: {
          for (final e in (json['em_vigor'] as Map<String, dynamic>).entries)
            e.key: VersaoParametros.deJson(e.value as Map<String, dynamic>),
        },
        agendadas: [
          for (final v in json['agendadas'] as List<dynamic>)
            VersaoParametros.deJson(v as Map<String, dynamic>),
        ],
        propostas: [
          for (final p in json['propostas'] as List<dynamic>)
            PropostaParametros.deJson(p as Map<String, dynamic>),
        ],
      );

  final Map<String, List<String>> campos;
  final Map<String, VersaoParametros> emVigor;
  final List<VersaoParametros> agendadas;
  final List<PropostaParametros> propostas;
}

// --- Operadores, bancos e propostas (RF-BKO-07, RF-BKO-03) ----------------------------------

class OperadorResumo {
  const OperadorResumo({
    required this.id,
    required this.nome,
    required this.email,
    required this.papel,
    required this.estado,
    this.bancoId,
    this.banco,
    this.bloqueadoAte,
    this.conviteExpiraEm,
  });

  factory OperadorResumo.deJson(Map<String, dynamic> json) => OperadorResumo(
    id: json['id'] as String,
    nome: json['nome'] as String,
    email: json['email'] as String,
    papel: json['papel'] as String,
    estado: json['estado'] as String,
    bancoId: json['banco_id'] as String?,
    banco: json['banco'] as String?,
    bloqueadoAte: json['bloqueado_ate'] == null
        ? null
        : DateTime.parse(json['bloqueado_ate'] as String),
    conviteExpiraEm: json['convite_expira_em'] == null
        ? null
        : DateTime.parse(json['convite_expira_em'] as String),
  );

  final String id;
  final String nome;
  final String email;
  final String papel;

  /// ativo | convidado | inativo
  final String estado;
  final String? bancoId;
  final String? banco;
  final DateTime? bloqueadoAte;
  final DateTime? conviteExpiraEm;
}

class BancoResumo {
  const BancoResumo({
    required this.id,
    required this.codigo,
    required this.nome,
    required this.diaProcessamentoSalarios,
    required this.custodiaFlg,
    required this.ativo,
  });

  factory BancoResumo.deJson(Map<String, dynamic> json) => BancoResumo(
    id: json['id'] as String,
    codigo: json['codigo'] as String,
    nome: json['nome'] as String,
    diaProcessamentoSalarios: json['dia_processamento_salarios'] as int,
    custodiaFlg: json['custodia_flg'] as bool,
    ativo: json['ativo'] as bool,
  );

  final String id;
  final String codigo;
  final String nome;
  final int diaProcessamentoSalarios;
  final bool custodiaFlg;
  final bool ativo;

  Map<String, Object?> paraDados() => {
    'codigo': codigo,
    'nome': nome,
    'dia_processamento_salarios': diaProcessamentoSalarios,
    'custodia_flg': custodiaFlg,
    'ativo': ativo,
  };
}

class PropostaAdmin {
  const PropostaAdmin({
    required this.id,
    required this.tipo,
    required this.dados,
    required this.motivo,
    required this.estado,
    required this.propostoPor,
    required this.criadoEm,
    this.alvoId,
    this.alvo,
    this.decididoPor,
    this.decididoEm,
    this.notaDecisao,
    this.exigeCompliance = false,
  });

  factory PropostaAdmin.deJson(Map<String, dynamic> json) => PropostaAdmin(
    id: json['id'] as String,
    tipo: json['tipo'] as String,
    alvoId: json['alvo_id'] as String?,
    alvo: json['alvo'] as String?,
    dados: Map<String, Object?>.from(json['dados'] as Map),
    motivo: json['motivo'] as String,
    estado: json['estado'] as String,
    propostoPor: PessoaRef.deJson(json['proposto_por'])!,
    decididoPor: PessoaRef.deJson(json['decidido_por']),
    decididoEm: json['decidido_em'] == null
        ? null
        : DateTime.parse(json['decidido_em'] as String),
    notaDecisao: json['nota_decisao'] as String?,
    criadoEm: DateTime.parse(json['criado_em'] as String),
    exigeCompliance: json['exige_compliance'] as bool? ?? false,
  );

  final String id;
  final String tipo;
  final String? alvoId;
  final String? alvo;
  final Map<String, Object?> dados;
  final String motivo;
  final String estado;
  final PessoaRef propostoPor;
  final PessoaRef? decididoPor;
  final DateTime? decididoEm;
  final String? notaDecisao;
  final DateTime criadoEm;

  /// Criar, promover ou reativar uma conta da Kixi: aprova-a o Compliance, não outro
  /// Operador Kixi (revisão de segurança A2).
  final bool exigeCompliance;
}

/// GET/PUT /admin/parametros, /admin/operadores, /admin/bancos e /admin/propostas.
/// Propor e aprovar: Operador Kixi (outro operador aprova, com um código TOTP novo).
class ServicoAdministracao {
  ServicoAdministracao(this._api);

  final ClienteApi _api;

  Future<EstadoParametros> parametros() async => EstadoParametros.deJson(
    await _api.obter<Map<String, dynamic>>('/admin/parametros'),
  );

  /// Só os campos que mudam; entra em vigor em `vigenteDesde` (a partir de amanhã).
  Future<void> proporParametros({
    required String chave,
    required Map<String, Object?> valores,
    required DateTime vigenteDesde,
    required String justificacao,
  }) => _api.substituir<void>(
    '/admin/parametros',
    corpo: {
      'chave': chave,
      'valores': valores,
      'vigente_desde': _data(vigenteDesde),
      'justificacao': justificacao,
    },
  );

  Future<void> aprovarParametros(String id, String codigoTotp) =>
      _api.enviar<void>(
        '/admin/parametros/$id/aprovar',
        corpo: {'codigo_totp': codigoTotp},
      );

  Future<void> rejeitarParametros(String id, String nota) => _api.enviar<void>(
    '/admin/parametros/$id/rejeitar',
    corpo: {'nota': nota},
  );

  Future<List<OperadorResumo>> operadores() async => [
    for (final o in await _api.obter<List<dynamic>>('/admin/operadores'))
      OperadorResumo.deJson(o as Map<String, dynamic>),
  ];

  Future<List<BancoResumo>> bancos() async => [
    for (final b in await _api.obter<List<dynamic>>('/admin/bancos'))
      BancoResumo.deJson(b as Map<String, dynamic>),
  ];

  Future<List<PropostaAdmin>> propostas({String? estado}) async => [
    for (final p in await _api.obter<List<dynamic>>(
      '/admin/propostas',
      query: {'estado': ?estado},
    ))
      PropostaAdmin.deJson(p as Map<String, dynamic>),
  ];

  Future<void> propor({
    required String tipo,
    String? alvoId,
    Map<String, Object?> dados = const {},
    required String motivo,
  }) => _api.enviar<void>(
    '/admin/propostas',
    corpo: {'tipo': tipo, 'alvo_id': alvoId, 'dados': dados, 'motivo': motivo},
  );

  Future<void> aprovar(String id, String codigoTotp) => _api.enviar<void>(
    '/admin/propostas/$id/aprovar',
    corpo: {'codigo_totp': codigoTotp},
  );

  Future<void> rejeitar(String id, String nota) =>
      _api.enviar<void>('/admin/propostas/$id/rejeitar', corpo: {'nota': nota});

  static String _data(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}-'
      '${d.month.toString().padLeft(2, '0')}-'
      '${d.day.toString().padLeft(2, '0')}';
}
