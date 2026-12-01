import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_ui/kixi_ui.dart';

void main() {
  test('S4: estados de ciclo, lote, exceção e contribuição em português', () {
    const esperados = {
      'em_cobranca': 'Em cobrança',
      'reconciliado': 'Reconciliado',
      'suspenso': 'Suspenso',
      'fechado': 'Fechado',
      'gerado': 'Por aprovar',
      'aprovado': 'Aprovado',
      'enviado': 'Enviado',
      'envio_incerto': 'Envio incerto',
      'retorno_recebido': 'Retorno recebido',
      'recusado': 'Recusado',
      'rejeitado': 'Rejeitado',
      'aberta': 'Aberta',
      'escalada': 'Escalada',
      'resolvida': 'Resolvida',
      'por_gerar': 'Por gerar',
      'pendente': 'Pendente',
      'creditada': 'Creditada',
      'falha': 'Falha',
      'suspensa': 'Suspensa',
      'concluida': 'Concluída',
    };
    for (final MapEntry(:key, :value) in esperados.entries) {
      expect(KixiEstadoChip.rotulo(key), value, reason: key);
    }
  });

  testWidgets('as cores vêm do tema', (tester) async {
    final tema = KixiTema.claro();
    await tester.pumpWidget(
      MaterialApp(
        theme: tema,
        home: const Scaffold(
          body: Column(
            children: [
              KixiEstadoChip('falha'),
              KixiEstadoChip('creditada'),
              KixiEstadoChip('envio_incerto'),
            ],
          ),
        ),
      ),
    );
    final chips = tester.widgetList<Chip>(find.byType(Chip)).toList();
    expect(chips[0].backgroundColor, tema.colorScheme.errorContainer);
    expect(chips[1].backgroundColor, tema.colorScheme.secondaryContainer);
    expect(chips[2].backgroundColor, KixiCores.avisoClaro); // envio incerto
  });

  test('S5: estados da taxa anual', () {
    expect(KixiEstadoChip.rotulo('paga'), 'Paga');
    expect(KixiEstadoChip.rotulo('falhou'), 'Falhou');
    expect(KixiEstadoChip.rotulo('em_atraso'), 'Em atraso');
  });

  testWidgets('KixiGraficoBarras: barras proporcionais e anunciadas', (
    tester,
  ) async {
    final tema = KixiTema.claro();
    await tester.pumpWidget(
      MaterialApp(
        theme: tema,
        home: const Scaffold(
          body: KixiGraficoBarras(
            barras: [
              KixiBarra(rotulo: 'Set', valor: 50, texto: '14,2'),
              KixiBarra(rotulo: 'Out', valor: 100, texto: '21,6'),
            ],
          ),
        ),
      ),
    );
    expect(find.text('21,6'), findsOneWidget);
    expect(find.bySemanticsLabel('Out: 21,6'), findsOneWidget);
  });
}
