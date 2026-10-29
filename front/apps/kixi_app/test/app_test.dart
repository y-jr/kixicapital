import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_app/app.dart';

void main() {
  testWidgets('abre no primeiro separador e navega para o segundo', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          sessaoProvider.overrideWithValue(ArmazenamentoSessaoEmMemoria()),
        ],
        child: const KixiApp(),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Kixi Capital'), findsOneWidget);
    await tester.tap(find.text('Carteira').last);
    await tester.pumpAndSettle();
    expect(find.text('Por implementar'), findsOneWidget);
    expect(find.text('RF-CAR-01'), findsOneWidget);
  });
}
