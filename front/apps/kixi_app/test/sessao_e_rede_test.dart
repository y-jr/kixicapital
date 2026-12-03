import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart' show ProviderBase;
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_app/app.dart';
import 'package:kixi_app/features/carteira/carteira_pagina.dart';
import 'package:kixi_app/features/mercado/mercado_pagina.dart';
import 'package:kixi_core/kixi_core.dart';

import 'apoio.dart';

ProviderContainer containerDe(WidgetTester tester) =>
    ProviderScope.containerOf(tester.element(find.byType(KixiApp)));

int contar(ServidorFalso servidor, String caminho) =>
    servidor.consultas.where((c) => c.$1 == 'GET' && c.$2 == caminho).length;

void main() {
  testWidgets(
    'TC-24 (RNF-16): o mercado pede a lista e a capacidade uma só vez',
    (tester) async {
      final (servidor, _) = await abrirApp(
        tester,
        papelComSessao: 'participante',
        preparar: (s) => s.respostas['/kixikilas'] = (_) => json(200, [
          kixikilaJson(),
          {...kixikilaJson(id: 'k-2'), 'nivel': 'primario'},
        ]),
      );
      expect(contar(servidor, '/kixikilas'), 1);
      expect(contar(servidor, '/me/capacidade'), 1);
      expect(find.text('Compatíveis · 2'), findsOneWidget);

      // O filtro de nível é aplicado no dispositivo: não volta a pedir a lista.
      await tester.tap(find.text('Nível'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Primário').last);
      await tester.pumpAndSettle();
      expect(find.text('Compatíveis · 1'), findsOneWidget);
      expect(find.text('Mercado primário'), findsOneWidget);
      expect(find.text('Mercado terciário'), findsNothing);

      // Trocar de separador e voltar usa o que já está em memória.
      await tester.tap(find.text('Carteira').last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Mercado').last);
      await tester.pumpAndSettle();
      expect(contar(servidor, '/kixikilas'), 1);
      expect(contar(servidor, '/me/capacidade'), 1);
      expect(
        servidor.consultas.where((c) => c.$2 == '/kixikilas').single.$3,
        isEmpty,
        reason: 'sem ?nivel=: um só pedido serve todos os níveis',
      );
    },
  );

  testWidgets('um erro 4xx não se repete sozinho (sem novas tentativas)', (
    tester,
  ) async {
    final (servidor, _) = await abrirApp(
      tester,
      papelComSessao: 'participante',
      preparar: (s) =>
          s.respostas['/kixikilas'] = (_) =>
              json(403, {'code': 'proibido', 'status': 403}),
    );
    await tester.pump(const Duration(seconds: 30));
    await tester.pumpAndSettle();
    expect(contar(servidor, '/kixikilas'), 1);
    expect(find.text('Tentar de novo'), findsOneWidget);
  });

  testWidgets(
    'MASVS: ao terminar a sessão, os dados do utilizador saem da memória',
    (tester) async {
      final (servidor, _) = await abrirApp(
        tester,
        papelComSessao: 'participante',
        preparar: (s) {
          s.respostas['/kixikilas'] = (_) => json(200, [kixikilaJson()]);
          s.respostas['/auth/sair'] = (_) => json(204, null);
        },
      );
      final container = containerDe(tester);
      await tester.tap(find.text('Nível'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Primário').last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Carteira').last);
      await tester.pumpAndSettle();
      expect(find.text('COMPROMETIDO POR MÊS'), findsOneWidget);
      // O mercado continua em cache enquanto se vê a carteira.
      expect(container.exists(mercadoListaProvider), isTrue);
      expect(container.exists(capacidadeProvider), isTrue);

      await tester.tap(find.text('Perfil').last);
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.text('Terminar sessão'),
        300,
        scrollable: find.byType(Scrollable).first,
      );
      final antes = servidor.consultas.length;
      await tocarVisivel(tester, find.text('Terminar sessão'));
      expect(find.text('Já tenho conta'), findsOneWidget);

      // Nada com dados do utilizador fica em memória, nem o que estava em cache.
      for (final provider in <ProviderBase<Object?>>[
        mercadoListaProvider,
        capacidadeProvider,
        resumoCarteiraProvider,
        perfilProvider,
      ]) {
        expect(container.exists(provider), isFalse, reason: '$provider');
      }
      // O filtro volta ao valor inicial para quem entrar a seguir.
      expect(container.read(nivelFiltroProvider), isNull);
      // Depois de sair, só o POST /auth/sair: nenhum ecrã voltou a pedir dados.
      expect(servidor.consultas.skip(antes).map((c) => c.$2), ['/auth/sair']);
    },
  );
}
