import 'package:flutter/foundation.dart';

/// Configuração por `--dart-define`, ex.:
/// `flutter run --dart-define=KIXI_API_URL=https://staging.kixicapital.ao`
/// (em debug, ou no Android e no iOS; na web em release a API é sempre a própria origem).
class KixiConfig {
  const KixiConfig({required this.apiUrl, this.refreshEmCookie = kIsWeb});

  factory KixiConfig.doAmbiente() {
    const definida = bool.hasEnvironment('KIXI_API_URL');
    const doBuild = String.fromEnvironment(
      'KIXI_API_URL',
      defaultValue: 'http://localhost:8000',
    );
    return KixiConfig(
      apiUrl: resolverApiUrl(
        web: kIsWeb,
        release: kReleaseMode,
        definida: definida,
        doBuild: doBuild,
        origem: kIsWeb ? Uri.base.origin : '',
      ),
    );
  }

  /// O URL da API conforme o build (separado do [KixiConfig.doAmbiente] para se testar).
  ///
  /// - Web em release: SEMPRE a própria origem (o proxy encaminha `/api/*`). O cookie
  ///   `HttpOnly` do refresh é `__Host-` (sem `Domain`, `Path=/`) e fica isolado por
  ///   origem: cada uma das 3 apps só o tem se falar com a API na sua origem. Um build
  ///   de release com `--dart-define=KIXI_API_URL` falha logo no arranque, em vez de
  ///   partilhar (ou perder) a sessão com outra origem. O mesmo build serve staging e
  ///   produção (RNF-19).
  /// - Debug/dev e Android/iOS: `KIXI_API_URL` (por omissão `http://localhost:8000`).
  /// - Em release, só HTTPS: tokens e dados pessoais nunca em claro na rede.
  static String resolverApiUrl({
    required bool web,
    required bool release,
    required bool definida,
    required String doBuild,
    required String origem,
  }) {
    if (web && release && definida) {
      throw StateError(
        'Na web em release a API é a própria origem: não compilar com '
        'KIXI_API_URL',
      );
    }
    final apiUrl = (web && release) ? origem : doBuild;
    if (release && !apiUrl.startsWith('https://')) {
      throw StateError('A API tem de usar https em release');
    }
    return apiUrl;
  }

  final String apiUrl;

  /// Na web, o refresh token vive num cookie `HttpOnly` posto pelo servidor
  /// (`ContratoSessaoWeb`); no Android e no iOS vai no corpo e fica no armazenamento
  /// seguro. Os testes escolhem o modo.
  final bool refreshEmCookie;

  String get baseApiV1 => '$apiUrl/api/v1';
}
