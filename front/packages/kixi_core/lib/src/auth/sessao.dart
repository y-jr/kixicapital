import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Onde ficam os tokens da sessão. Nunca em SharedPreferences.
///
/// O [guardar] aceita `refresh: null` na web, onde o refresh token está num cookie
/// `HttpOnly` que a app não vê (ver `ContratoSessaoWeb`); aí [tokenRefresh] é sempre null.
abstract interface class ArmazenamentoSessao {
  Future<String?> tokenAcesso();
  Future<String?> tokenRefresh();
  Future<void> guardar({required String acesso, String? refresh});
  Future<void> terminar();
}

/// - Android/iOS: Keystore e Keychain (MASVS-L1). No iOS, só neste dispositivo e depois do
///   primeiro desbloqueio: não vai para backups do iCloud nem para outro iPhone.
/// - Web ([web] = true): o token de acesso fica só em memória e o refresh token não se
///   guarda em lado nenhum: o servidor põe-no num cookie `HttpOnly; Secure;
///   SameSite=Strict`, fora do alcance de um XSS (revisão de segurança S0 passo 4; ASVS
///   V3.2.3, V3.4). Recarregar a página recupera a sessão pelo cookie (`/auth/refresh`).
class ArmazenamentoSessaoSeguro implements ArmazenamentoSessao {
  ArmazenamentoSessaoSeguro({
    FlutterSecureStorage? armazenamento,
    this.web = kIsWeb,
  }) : _armazenamento =
           armazenamento ??
           const FlutterSecureStorage(
             iOptions: IOSOptions(
               accessibility: KeychainAccessibility.first_unlock_this_device,
             ),
             webOptions: WebOptions(useSessionStorage: true),
           );

  final FlutterSecureStorage _armazenamento;

  /// Na web nada vai para o armazenamento do browser.
  final bool web;
  static const _chaveAcesso = 'kixi.acesso';
  static const _chaveRefresh = 'kixi.refresh';

  /// Na web, o token de acesso (15 min) não sai da memória.
  String? _acessoEmMemoria;

  @override
  Future<String?> tokenAcesso() async =>
      web ? _acessoEmMemoria : _armazenamento.read(key: _chaveAcesso);

  @override
  Future<String?> tokenRefresh() async =>
      web ? null : _armazenamento.read(key: _chaveRefresh);

  @override
  Future<void> guardar({required String acesso, String? refresh}) async {
    if (web) {
      _acessoEmMemoria = acesso;
      return;
    }
    if (refresh == null) {
      throw ArgumentError.notNull('refresh');
    }
    // O refresh primeiro: se a app morrer a meio, fica o refresh novo e um acesso antigo
    // (que se renova); ao contrário, o refresh antigo já rodado revogaria a sessão.
    await _armazenamento.write(key: _chaveRefresh, value: refresh);
    await _armazenamento.write(key: _chaveAcesso, value: acesso);
  }

  @override
  Future<void> terminar() async {
    _acessoEmMemoria = null;
    // Na web também apaga o refresh que versões anteriores deixavam no sessionStorage.
    await _armazenamento.deleteAll();
  }
}

/// Para testes e pré-visualizações.
class ArmazenamentoSessaoEmMemoria implements ArmazenamentoSessao {
  String? _acesso;
  String? _refresh;

  @override
  Future<String?> tokenAcesso() async => _acesso;

  @override
  Future<String?> tokenRefresh() async => _refresh;

  @override
  Future<void> guardar({required String acesso, String? refresh}) async {
    _refresh = refresh;
    _acesso = acesso;
  }

  @override
  Future<void> terminar() async => _acesso = _refresh = null;
}
