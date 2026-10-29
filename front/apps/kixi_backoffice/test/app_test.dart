import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_backoffice/app.dart';

void main() {
  testWidgets('abre no primeiro separador e navega para o segundo', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          sessaoProvider.overrideWithValue(ArmazenamentoSessaoEmMemoria()),
        ],
        child: const KixiBackofficeApp(),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Backoffice Kixi'), findsOneWidget);
    await tester.tap(find.text('Lotes').last);
    await tester.pumpAndSettle();
    expect(find.text('Por implementar'), findsOneWidget);
    expect(find.text('RF-LIQ-04'), findsOneWidget);
  });
}
