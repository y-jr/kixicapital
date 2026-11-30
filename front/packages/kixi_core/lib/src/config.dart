import 'package:flutter/foundation.dart';

/// Configuração por `--dart-define`, ex.:
/// `flutter run --dart-define=KIXI_API_URL=https://staging.kixicapital.ao`
class KixiConfig {
  const KixiConfig({required this.apiUrl});

  factory KixiConfig.doAmbiente() {
    const apiUrl = String.fromEnvironment(
      'KIXI_API_URL',
      defaultValue: 'http://localhost:8000',
    );
    // Em release, só HTTPS: tokens e dados pessoais nunca em claro na rede.
    if (kReleaseMode && !apiUrl.startsWith('https://')) {
      throw StateError('KIXI_API_URL tem de usar https em release');
    }
    return const KixiConfig(apiUrl: apiUrl);
  }

  final String apiUrl;

  String get baseApiV1 => '$apiUrl/api/v1';
}
