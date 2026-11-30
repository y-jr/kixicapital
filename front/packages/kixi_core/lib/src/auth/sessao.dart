import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Onde ficam os tokens da sessão. Nunca em SharedPreferences.
abstract interface class ArmazenamentoSessao {
  Future<String?> tokenAcesso();
  Future<String?> tokenRefresh();
  Future<void> guardar({required String acesso, required String refresh});
  Future<void> terminar();
}

/// - Android/iOS: Keystore e Keychain (MASVS-L1). No iOS, só neste dispositivo e depois do
///   primeiro desbloqueio: não vai para backups do iCloud nem para outro iPhone.
/// - Web: o token de acesso fica só em memória e o refresh no sessionStorage do
///   separador, e não no localStorage, onde um XSS o leria junto com a chave que o cifra
///   (revisão de segurança S0 passo 4; ASVS V3.2.3). Fechar o separador termina a sessão.
///   A solução final é o refresh num cookie HttpOnly (a fazer com o backend).
class ArmazenamentoSessaoSeguro implements ArmazenamentoSessao {
  ArmazenamentoSessaoSeguro([FlutterSecureStorage? armazenamento])
    : _armazenamento =
          armazenamento ??
          const FlutterSecureStorage(
            iOptions: IOSOptions(
              accessibility: KeychainAccessibility.first_unlock_this_device,
            ),
            webOptions: WebOptions(useSessionStorage: true),
          );

  final FlutterSecureStorage _armazenamento;
  static const _chaveAcesso = 'kixi.acesso';
  static const _chaveRefresh = 'kixi.refresh';

  /// Na web, o token de acesso (15 min) não sai da memória.
  String? _acessoEmMemoria;

  @override
  Future<String?> tokenAcesso() async =>
      kIsWeb ? _acessoEmMemoria : _armazenamento.read(key: _chaveAcesso);

  @override
  Future<String?> tokenRefresh() => _armazenamento.read(key: _chaveRefresh);

  @override
  Future<void> guardar({
    required String acesso,
    required String refresh,
  }) async {
    // O refresh primeiro: se a app morrer a meio, fica o refresh novo e um acesso antigo
    // (que se renova); ao contrário, o refresh antigo já rodado revogaria a sessão.
    await _armazenamento.write(key: _chaveRefresh, value: refresh);
    if (kIsWeb) {
      _acessoEmMemoria = acesso;
    } else {
      await _armazenamento.write(key: _chaveAcesso, value: acesso);
    }
  }

  @override
  Future<void> terminar() async {
    _acessoEmMemoria = null;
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
  Future<void> guardar({
    required String acesso,
    required String refresh,
  }) async {
    _refresh = refresh;
    _acesso = acesso;
  }

  @override
  Future<void> terminar() async => _acesso = _refresh = null;
}
