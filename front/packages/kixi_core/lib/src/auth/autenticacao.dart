import 'dart:convert';

import '../api/cliente_api.dart';
import '../modelos/papel.dart';
import 'sessao.dart';

/// Desafio de código por SMS (registo, 2FA do login, recuperação).
class Desafio {
  const Desafio({required this.id, required this.reenviarEm});

  factory Desafio.deJson(Map<String, dynamic> json) => Desafio(
    id: json['desafio_id'] as String,
    reenviarEm: Duration(seconds: (json['reenviar_em_segundos'] as int?) ?? 60),
  );

  final String id;
  final Duration reenviarEm;
}

class Banco {
  const Banco({required this.id, required this.codigo, required this.nome});

  factory Banco.deJson(Map<String, dynamic> json) => Banco(
    id: json['id'] as String,
    codigo: json['codigo'] as String,
    nome: json['nome'] as String,
  );

  final String id;
  final String codigo;
  final String nome;
}

/// Dados do registo (RF-AUT-01, RF-AUT-06). Os nomes seguem o contrato da API.
class DadosRegisto {
  const DadosRegisto({
    required this.nomeCompleto,
    required this.dataNascimento,
    required this.bilheteIdentidade,
    required this.nif,
    required this.telefone,
    required this.email,
    required this.bancoId,
    required this.numeroConta,
    required this.palavraPasse,
    required this.termosVersao,
    required this.aceitaPartilhaComBanco,
    required this.aceitaDebitoAutorizado,
  });

  final String nomeCompleto;
  final DateTime dataNascimento;
  final String bilheteIdentidade;
  final String nif;
  final String telefone;
  final String email;
  final String bancoId;
  final String numeroConta;
  final String palavraPasse;
  final String termosVersao;
  final bool aceitaPartilhaComBanco;
  final bool aceitaDebitoAutorizado;

  Map<String, dynamic> paraJson() => {
    'nome_completo': nomeCompleto,
    'data_nascimento':
        '${dataNascimento.year.toString().padLeft(4, '0')}-'
        '${dataNascimento.month.toString().padLeft(2, '0')}-'
        '${dataNascimento.day.toString().padLeft(2, '0')}',
    'bilhete_identidade': bilheteIdentidade,
    'nif': nif,
    'telefone': telefone,
    'email': email,
    'banco_id': bancoId,
    'numero_conta': numeroConta,
    'palavra_passe': palavraPasse,
    'aceita_termos_versao': termosVersao,
    'aceita_partilha_com_banco': aceitaPartilhaComBanco,
    'aceita_debito_autorizado': aceitaDebitoAutorizado,
  };
}

/// Quem tem a sessão aberta, lido do token de acesso (sem o validar: quem valida é a
/// API; aqui só serve para a navegação).
class Utilizador {
  const Utilizador({required this.id, required this.papel, this.bancoId});

  final String id;
  final Papel papel;
  final String? bancoId;

  static Utilizador? doToken(String? token) {
    if (token == null) return null;
    final partes = token.split('.');
    if (partes.length != 3) return null;
    try {
      final carga = jsonDecode(
        utf8.decode(base64Url.decode(base64Url.normalize(partes[1]))),
      ) as Map<String, dynamic>;
      return Utilizador(
        id: carga['sub'] as String,
        papel: Papel.deValor(carga['papel'] as String),
        bancoId: carga['banco'] as String?,
      );
    } on Object {
      return null;
    }
  }
}

/// Casos de uso da autenticação (RF-AUT-01 a 05, RF-BKO-07) sobre a API.
class ServicoAutenticacao {
  ServicoAutenticacao(this._api, this._sessao);

  final ClienteApi _api;
  final ArmazenamentoSessao _sessao;

  Future<List<Banco>> bancos() async {
    final lista = await _api.obter<List<dynamic>>('/bancos');
    return [for (final b in lista) Banco.deJson(b as Map<String, dynamic>)];
  }

  Future<Desafio> registar(DadosRegisto dados) async => Desafio.deJson(
    await _api.enviar('/auth/registo', corpo: dados.paraJson()),
  );

  Future<void> verificarTelefone(String desafioId, String codigo) =>
      _api.enviar<void>(
        '/auth/otp/verificar',
        corpo: {'desafio_id': desafioId, 'codigo': codigo},
      );

  Future<Duration> reenviarCodigo(String desafioId) async {
    final resposta = await _api.enviar<Map<String, dynamic>>(
      '/auth/otp/reenviar',
      corpo: {'desafio_id': desafioId},
    );
    return Duration(seconds: resposta['reenviar_em_segundos'] as int);
  }

  Future<void> verificarEmail(String token) =>
      _api.enviar<void>('/auth/email/verificar', corpo: {'token': token});

  /// Convite de um operador (RF-BKO-07): o nome, o e-mail e o URI otpauth da aplicação
  /// autenticadora. Não gasta o convite.
  Future<ConviteOperador> abrirConvite(String token) async =>
      ConviteOperador.deJson(
        await _api.enviar('/auth/convite/abrir', corpo: {'token': token}),
      );

  /// Define a palavra-passe e confirma a aplicação autenticadora. Depois, entra pelo login.
  Future<void> aceitarConvite(
    String token,
    String palavraPasse,
    String codigoTotp,
  ) => _api.enviar<void>(
    '/auth/convite/aceitar',
    corpo: {
      'token': token,
      'palavra_passe': palavraPasse,
      'codigo_totp': codigoTotp,
    },
  );

  /// 1.º passo do login: devolve o desafio do código SMS (2FA obrigatório).
  Future<Desafio> entrar(String identificador, String palavraPasse) async =>
      Desafio.deJson(
        await _api.enviar(
          '/auth/login',
          corpo: {
            'identificador': identificador,
            'palavra_passe': palavraPasse,
          },
        ),
      );

  /// 2.º passo: o código SMS. Guarda os tokens no armazenamento seguro.
  Future<Utilizador> confirmarCodigo(String desafioId, String codigo) async =>
      _guardarTokens(
        await _api.enviar(
          '/auth/2fa',
          corpo: {'desafio_id': desafioId, 'codigo': codigo},
        ),
      );

  /// Operadores (mockup B01): palavra-passe e código TOTP no mesmo passo.
  Future<Utilizador> entrarOperador(
    String email,
    String palavraPasse,
    String codigoTotp,
  ) async => _guardarTokens(
    await _api.enviar(
      '/auth/operador/login',
      corpo: {
        'email': email,
        'palavra_passe': palavraPasse,
        'codigo_totp': codigoTotp,
      },
    ),
  );

  Future<Desafio> pedirRecuperacao(String identificador) async =>
      Desafio.deJson(
        await _api.enviar(
          '/auth/recuperar',
          corpo: {'identificador': identificador},
        ),
      );

  Future<void> concluirRecuperacao(
    String desafioId,
    String codigo,
    String novaPalavraPasse,
  ) => _api.enviar<void>(
    '/auth/recuperar/concluir',
    corpo: {
      'desafio_id': desafioId,
      'codigo': codigo,
      'nova_palavra_passe': novaPalavraPasse,
    },
  );

  /// Termina a sessão no servidor (também revoga o token de acesso) e no dispositivo. Na
  /// web vai sempre, com o corpo vazio: o servidor revoga a sessão do cookie e apaga-o.
  Future<void> sair() async {
    try {
      if (_api.refreshEmCookie) {
        await _api.enviar<void>('/auth/sair');
      } else if (await _sessao.tokenRefresh() case final refresh?) {
        await _api.enviar<void>(
          '/auth/sair',
          corpo: {'refresh_token': refresh},
        );
      }
    } finally {
      await _sessao.terminar();
    }
  }

  /// Na web a resposta não traz o refresh (vem no cookie HttpOnly) e, mesmo que traga,
  /// não se guarda.
  Future<Utilizador> _guardarTokens(Object? resposta) async {
    final dados = resposta! as Map<String, dynamic>;
    final acesso = dados['access_token'] as String;
    await _sessao.guardar(
      acesso: acesso,
      refresh: _api.refreshEmCookie ? null : dados['refresh_token'] as String,
    );
    return Utilizador.doToken(acesso)!;
  }
}

/// POST /auth/convite/abrir (RF-BKO-07).
class ConviteOperador {
  const ConviteOperador({
    required this.nome,
    required this.email,
    required this.otpauthUri,
    required this.expiraEm,
  });

  factory ConviteOperador.deJson(Map<String, dynamic> json) => ConviteOperador(
    nome: json['nome'] as String,
    email: json['email'] as String,
    otpauthUri: json['otpauth_uri'] as String,
    expiraEm: DateTime.parse(json['expira_em'] as String),
  );

  final String nome;
  final String email;
  final String otpauthUri;
  final DateTime expiraEm;

  /// O segredo TOTP (base32), para escrever à mão na aplicação autenticadora.
  String get chave => Uri.parse(otpauthUri).queryParameters['secret'] ?? '';
}
