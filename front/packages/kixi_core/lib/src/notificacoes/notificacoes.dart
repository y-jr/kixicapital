import '../api/cliente_api.dart';

/// Uma notificação da caixa (ecrã 15). O título e o detalhe vêm compostos do servidor.
class Notificacao {
  const Notificacao({
    required this.id,
    required this.evento,
    required this.categoria,
    required this.titulo,
    required this.detalhe,
    required this.criadoEm,
    required this.lida,
    this.kixikilaId,
    this.participacaoId,
  });

  factory Notificacao.deJson(Map<String, dynamic> json) => Notificacao(
    id: json['id'] as String,
    evento: json['evento'] as String,
    categoria: json['categoria'] as String,
    titulo: json['titulo'] as String,
    detalhe: json['detalhe'] as String,
    criadoEm: DateTime.parse(json['criado_em'] as String),
    lida: json['lida'] as bool,
    kixikilaId: json['kixikila_id'] as String?,
    participacaoId: json['participacao_id'] as String?,
  );

  final String id;

  /// O modelo (ex.: `sorteio_feito`): a app escolhe o ícone.
  final String evento;
  final String categoria;
  final String titulo;
  final String detalhe;
  final DateTime criadoEm;
  final bool lida;
  final String? kixikilaId;
  final String? participacaoId;

  Notificacao lidaAgora() => Notificacao(
    id: id,
    evento: evento,
    categoria: categoria,
    titulo: titulo,
    detalhe: detalhe,
    criadoEm: criadoEm,
    lida: true,
    kixikilaId: kixikilaId,
    participacaoId: participacaoId,
  );
}

class CaixaNotificacoes {
  const CaixaNotificacoes({
    required this.itens,
    required this.naoLidas,
    this.proximoCursor,
  });

  factory CaixaNotificacoes.deJson(Map<String, dynamic> json) =>
      CaixaNotificacoes(
        itens: [
          for (final n in json['itens'] as List)
            Notificacao.deJson(n as Map<String, dynamic>),
        ],
        proximoCursor: json['proximo_cursor'] as String?,
        naoLidas: json['nao_lidas'] as int,
      );

  final List<Notificacao> itens;

  /// Null: não há mais.
  final String? proximoCursor;
  final int naoLidas;
}

/// Ecrã 16 (RF-NOT-03).
class PreferenciasNotificacao {
  const PreferenciasNotificacao({
    required this.smsDebitosRecebimentos,
    required this.novasKixikilas,
    this.obrigatorias = const [],
    this.smsDesligavel = const [],
  });

  factory PreferenciasNotificacao.deJson(Map<String, dynamic> json) =>
      PreferenciasNotificacao(
        smsDebitosRecebimentos: json['sms_debitos_recebimentos'] as bool,
        novasKixikilas: json['novas_kixikilas'] as bool,
        obrigatorias: [
          for (final c in (json['obrigatorias'] as List?) ?? const [])
            c as String,
        ],
        smsDesligavel: [
          for (final c in (json['sms_desligavel'] as List?) ?? const [])
            c as String,
        ],
      );

  /// Só o SMS: os avisos continuam por e-mail e na app.
  final bool smsDebitosRecebimentos;

  /// Opt-in; desligado por omissão.
  final bool novasKixikilas;

  /// Categorias que não se desligam (sem interruptor).
  final List<String> obrigatorias;

  /// Categorias cujo SMS se pode desligar.
  final List<String> smsDesligavel;

  PreferenciasNotificacao copiar({
    bool? smsDebitosRecebimentos,
    bool? novasKixikilas,
  }) => PreferenciasNotificacao(
    smsDebitosRecebimentos:
        smsDebitosRecebimentos ?? this.smsDebitosRecebimentos,
    novasKixikilas: novasKixikilas ?? this.novasKixikilas,
    obrigatorias: obrigatorias,
    smsDesligavel: smsDesligavel,
  );

  Map<String, dynamic> paraJson() => {
    'sms_debitos_recebimentos': smsDebitosRecebimentos,
    'novas_kixikilas': novasKixikilas,
  };
}

/// Rótulo das categorias de notificação (ecrã 16).
const rotulosCategoriaNotificacao = {
  'seguranca': 'Segurança da conta',
  'debito': 'Aviso prévio de débito',
  'recebimento': 'Recebimentos',
  'validacao': 'Validação da conta',
  'candidatura': 'Candidaturas',
  'mandato': 'Mandato de débito',
  'ativacao': 'Ativação da kixikila',
  'falha': 'Falhas e suspensão',
  'cancelamento': 'Cancelamento',
  'taxa': 'Taxa anual',
  'mercado': 'Novas kixikilas',
};

String rotuloCategoriaNotificacao(String categoria) =>
    rotulosCategoriaNotificacao[categoria] ?? categoria;

/// Um telemóvel registado para push (RF-NOT-02). O token nunca volta.
class Dispositivo {
  const Dispositivo({
    required this.id,
    required this.plataforma,
    required this.criadoEm,
  });

  factory Dispositivo.deJson(Map<String, dynamic> json) => Dispositivo(
    id: json['id'] as String,
    plataforma: json['plataforma'] as String,
    criadoEm: DateTime.parse(json['criado_em'] as String),
  );

  final String id;
  final String plataforma;
  final DateTime criadoEm;
}

/// Caixa, preferências e dispositivos do próprio participante (RF-NOT).
class ServicoNotificacoes {
  ServicoNotificacoes(this._api);

  final ClienteApi _api;

  Future<CaixaNotificacoes> caixa({String? cursor}) async =>
      CaixaNotificacoes.deJson(
        await _api.obter('/me/notificacoes', query: {'cursor': ?cursor}),
      );

  /// O número do sino.
  Future<int> naoLidas() async {
    final r = await _api.obter<Map<String, dynamic>>(
      '/me/notificacoes/nao-lidas',
    );
    return r['nao_lidas'] as int;
  }

  Future<void> marcarLida(String id) =>
      _api.enviar<void>('/me/notificacoes/$id/lida');

  /// Devolve quantas foram marcadas.
  Future<int> marcarTodasLidas() async {
    final r = await _api.enviar<Map<String, dynamic>>('/me/notificacoes/lidas');
    return r['marcadas'] as int;
  }

  Future<PreferenciasNotificacao> preferencias() async =>
      PreferenciasNotificacao.deJson(
        await _api.obter('/me/notificacoes/preferencias'),
      );

  Future<PreferenciasNotificacao> guardarPreferencias(
    PreferenciasNotificacao p,
  ) async => PreferenciasNotificacao.deJson(
    await _api.substituir('/me/notificacoes/preferencias', corpo: p.paraJson()),
  );

  /// RF-NOT-02: o token de push do telemóvel (Android ou iOS), depois do login. Não se
  /// chama na web. O mesmo token outra vez devolve o mesmo registo.
  // TODO(RF-NOT-02): obter o token do FCM (firebase_messaging) e chamar isto ao entrar.
  Future<Dispositivo> registarDispositivo({
    required String token,
    required String plataforma,
  }) async => Dispositivo.deJson(
    await _api.enviar(
      '/me/dispositivos',
      corpo: {'token': token, 'plataforma': plataforma},
    ),
  );

  /// Ao terminar sessão no telemóvel.
  Future<void> removerDispositivo(String id) =>
      _api.apagar<void>('/me/dispositivos/$id');
}
