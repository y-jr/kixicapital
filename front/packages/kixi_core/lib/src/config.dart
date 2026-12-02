import 'package:flutter/foundation.dart';

/// Configuração por `--dart-define`, ex.:
/// `flutter run --dart-define=KIXI_API_URL=https://staging.kixicapital.ao`
class KixiConfig {
  const KixiConfig({required this.apiUrl});

  factory KixiConfig.doAmbiente() {
    const definida = bool.hasEnvironment('KIXI_API_URL');
    const doBuild = String.fromEnvironment(
      'KIXI_API_URL',
      defaultValue: 'http://localhost:8000',
    );
    // Na web em release, sem URL compilada, a API é a própria origem (o proxy encaminha
    // /api/*): o mesmo build serve staging e produção (RNF-19).
    final apiUrl = (kIsWeb && kReleaseMode && !definida)
        ? Uri.base.origin
        : doBuild;
    // Em release, só HTTPS: tokens e dados pessoais nunca em claro na rede.
    if (kReleaseMode && !apiUrl.startsWith('https://')) {
      throw StateError('KIXI_API_URL tem de usar https em release');
    }
    return KixiConfig(apiUrl: apiUrl);
  }

  final String apiUrl;

  String get baseApiV1 => '$apiUrl/api/v1';
}
