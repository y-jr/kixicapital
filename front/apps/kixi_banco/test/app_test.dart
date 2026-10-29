import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_banco/app.dart';

void main() {
  testWidgets('abre no primeiro separador e navega para o segundo', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          sessaoProvider.overrideWithValue(ArmazenamentoSessaoEmMemoria()),
        ],
        child: const KixiBancoApp(),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Portal do Banco'), findsOneWidget);
    await tester.tap(find.text('Candidaturas').last);
    await tester.pumpAndSettle();
    expect(find.text('Por implementar'), findsOneWidget);
    expect(find.text('RF-CAN-04'), findsOneWidget);
  });
}
