import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Tokens guardados no armazenamento seguro do dispositivo (Keychain/Keystore; na web,
/// armazenamento cifrado do browser). Nunca em SharedPreferences.
abstract interface class ArmazenamentoSessao {
  Future<String?> tokenAcesso();
  Future<String?> tokenRefresh();
  Future<void> guardar({required String acesso, required String refresh});
  Future<void> terminar();
}

class ArmazenamentoSessaoSeguro implements ArmazenamentoSessao {
  ArmazenamentoSessaoSeguro([FlutterSecureStorage? armazenamento])
    : _armazenamento = armazenamento ?? const FlutterSecureStorage();

  final FlutterSecureStorage _armazenamento;
  static const _chaveAcesso = 'kixi.acesso';
  static const _chaveRefresh = 'kixi.refresh';

  @override
  Future<String?> tokenAcesso() => _armazenamento.read(key: _chaveAcesso);

  @override
  Future<String?> tokenRefresh() => _armazenamento.read(key: _chaveRefresh);

  @override
  Future<void> guardar({
    required String acesso,
    required String refresh,
  }) async {
    await _armazenamento.write(key: _chaveAcesso, value: acesso);
    await _armazenamento.write(key: _chaveRefresh, value: refresh);
  }

  @override
  Future<void> terminar() => _armazenamento.deleteAll();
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
    _acesso = acesso;
    _refresh = refresh;
  }

  @override
  Future<void> terminar() async => _acesso = _refresh = null;
}
