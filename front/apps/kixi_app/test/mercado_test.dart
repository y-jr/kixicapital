import 'package:flutter_test/flutter_test.dart';

import 'apoio.dart';

void main() {
  testWidgets('07: capacidade, filtros e cartões (RF-MKT-03 a 05)', (
    tester,
  ) async {
    await abrirApp(
      tester,
      papelComSessao: 'participante',
      // Antes de abrir: o mercado fica em cache ao trocar de separador.
      preparar: (s) => s.respostas['/kixikilas'] = (_) => json(200, [
        kixikilaJson(),
        kixikilaJson(id: 'k-2', compativel: false, motivo: 'excede_limite'),
      ]),
    );
    await tester.tap(find.text('Carteira').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Mercado').last);
    await tester.pumpAndSettle();

    expect(find.text('Salário 850.000,00 Kz'), findsOneWidget);
    expect(find.text('105.000,00 Kz'), findsOneWidget); // terciário disponível
    expect(find.text('Compatíveis · 1'), findsOneWidget);
    expect(find.text('Todas · 2'), findsOneWidget);
    expect(
      find.text('594.000,00 Kz'),
      findsOneWidget,
    ); // recebes (só a compatível)
    await tester.tap(find.text('Todas · 2'));
    await tester.pumpAndSettle();
    expect(find.text('Fora da capacidade'), findsOneWidget);
  });

  testWidgets('18: sem kixikilas compatíveis', (tester) async {
    await abrirApp(tester, papelComSessao: 'participante');
    expect(find.text('Ainda não há kixikilas compatíveis'), findsOneWidget);
  });

  testWidgets('08 → 09 → 10: candidatar com meses por ordem', (tester) async {
    final (servidor, _) = await abrirApp(
      tester,
      papelComSessao: 'participante',
      // Antes de abrir: o mercado fica em cache ao trocar de separador.
      preparar: (s) =>
          s.respostas['/kixikilas'] = (_) => json(200, [kixikilaJson()]),
    );
    servidor.respostas['/kixikilas/k-1'] = (_) => json(200, kixikilaJson());
    servidor.respostas['/kixikilas/k-1/candidaturas'] = (dados) => json(
      201,
      candidaturaJson(preferencias: [...dados['preferencias'] as List<int>]),
    );
    await tester.tap(find.text('Carteira').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Mercado').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('BPC'));
    await tester.pumpAndSettle();

    // 08: o que recebes e o impacto na capacidade.
    expect(find.text('Cabeça (6 × 100.000,00 Kz)'), findsOneWidget);
    expect(find.text('−6.000,00 Kz'), findsOneWidget);
    expect(find.text('Com esta 250.000,00 Kz'), findsOneWidget);
    await tester.tap(find.text('Candidatar-me'));
    await tester.pumpAndSettle();

    // 09: dezembro e depois fevereiro.
    expect(find.text('Em que meses preferes receber?'), findsOneWidget);
    await tester.tap(find.text('Dezembro 2026'));
    await tester.tap(find.text('Fevereiro 2027'));
    await tester.pump();
    expect(find.text('1.ª escolha'), findsOneWidget);
    expect(find.text('2.ª escolha'), findsOneWidget);
    await tester.tap(find.text('Submeter candidatura'));
    await tester.pumpAndSettle();

    final pedido = servidor.pedidos.lastWhere(
      (p) => p.$1 == '/kixikilas/k-1/candidaturas',
    );
    expect(pedido.$2, {
      'preferencias': [1, 3],
    });
    // 10
    expect(find.text('Candidatura enviada ao BAI'), findsOneWidget);
    expect(find.text('Dez 2026, Fev 2027'), findsOneWidget);
  });

  testWidgets('17: excede a capacidade, com os valores do erro', (
    tester,
  ) async {
    final (servidor, _) = await abrirApp(
      tester,
      papelComSessao: 'participante',
      // Antes de abrir: o mercado fica em cache ao trocar de separador.
      preparar: (s) =>
          s.respostas['/kixikilas'] = (_) => json(200, [kixikilaJson()]),
    );
    servidor.respostas['/kixikilas/k-1'] = (_) => json(200, kixikilaJson());
    servidor.respostas['/kixikilas/k-1/candidaturas'] = (_) => json(422, {
      'code': 'fora_da_capacidade',
      'compromisso_atual': 15000000,
      'contribuicao': 10000000,
      'total': 25000000 + 30000000,
      'limite': 25500000,
    });
    await tester.tap(find.text('Carteira').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Mercado').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('BPC'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Candidatar-me'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Dezembro 2026'));
    await tester.pump();
    await tester.tap(find.text('Submeter candidatura'));
    await tester.pumpAndSettle();

    expect(find.text('Esta kixikila excede a tua capacidade'), findsOneWidget);
    expect(find.text('550.000,00 Kz'), findsOneWidget);
    expect(find.text('255.000,00 Kz'), findsOneWidget);
  });

  testWidgets('08: com candidatura, pode desistir', (tester) async {
    final (servidor, _) = await abrirApp(
      tester,
      papelComSessao: 'participante',
      // Antes de abrir: o mercado fica em cache ao trocar de separador.
      preparar: (s) =>
          s.respostas['/kixikilas'] = (_) =>
              json(200, [kixikilaJson(minha: 'c-9')]),
    );
    servidor.respostas['/kixikilas/k-1'] = (_) =>
        json(200, kixikilaJson(minha: 'c-9'));
    servidor.respostas['/candidaturas/c-9'] = (_) => json(204, null);
    await tester.tap(find.text('Carteira').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Mercado').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Todas · 1'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('BPC'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Desistir da candidatura'));
    await tester.pumpAndSettle();
    expect(servidor.pedidos.map((p) => p.$1), contains('/candidaturas/c-9'));
    expect(find.textContaining('Desististe'), findsOneWidget);
  });
}
