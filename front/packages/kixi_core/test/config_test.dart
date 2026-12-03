import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_core/kixi_core.dart';

void main() {
  String resolver({
    required bool web,
    required bool release,
    bool definida = false,
    String doBuild = 'http://localhost:8000',
    String origem = 'https://app.kixicapital.ao',
  }) => KixiConfig.resolverApiUrl(
    web: web,
    release: release,
    definida: definida,
    doBuild: doBuild,
    origem: origem,
  );

  group('URL da API (revisão pós-S6, A1)', () {
    test('web em release: sempre a própria origem', () {
      expect(resolver(web: true, release: true), 'https://app.kixicapital.ao');
    });

    test('web em release com KIXI_API_URL falha no arranque', () {
      expect(
        () => resolver(
          web: true,
          release: true,
          definida: true,
          doBuild: 'https://api.outra.ao',
        ),
        throwsStateError,
      );
    });

    test('em debug, na web, usa KIXI_API_URL', () {
      expect(
        resolver(
          web: true,
          release: false,
          definida: true,
          doBuild: 'http://localhost:9000',
        ),
        'http://localhost:9000',
      );
      expect(resolver(web: true, release: false), 'http://localhost:8000');
    });

    test('Android/iOS em release: KIXI_API_URL, só com https', () {
      expect(
        resolver(
          web: false,
          release: true,
          definida: true,
          doBuild: 'https://api.kixicapital.ao',
        ),
        'https://api.kixicapital.ao',
      );
      expect(
        () => resolver(web: false, release: true, doBuild: 'http://x.ao'),
        throwsStateError,
      );
    });

    test('web em release servida por http falha', () {
      expect(
        () => resolver(web: true, release: true, origem: 'http://app.ao'),
        throwsStateError,
      );
    });
  });
}
