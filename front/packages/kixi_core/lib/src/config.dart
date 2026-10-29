/// Configuração por `--dart-define`, ex.:
/// `flutter run --dart-define=KIXI_API_URL=https://staging.kixicapital.ao`
class KixiConfig {
  const KixiConfig({required this.apiUrl});

  factory KixiConfig.doAmbiente() => const KixiConfig(
    apiUrl: String.fromEnvironment(
      'KIXI_API_URL',
      defaultValue: 'http://localhost:8000',
    ),
  );

  final String apiUrl;

  String get baseApiV1 => '$apiUrl/api/v1';
}
