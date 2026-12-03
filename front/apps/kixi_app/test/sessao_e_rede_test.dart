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
    'TC-24 (RNF-16): cada filtro pede a lista uma vez; separadores usam a cache',
    (tester) async {
      final (servidor, _) = await abrirApp(
        tester,
        papelComSessao: 'participante',
        // Os filtros vão para o servidor: o falso responde conforme o nível pedido.
        preparar: (s) => s.respostas['/kixikilas'] = (_) => json(
          200,
          mercadoJson([
            if (s.consultas.last.$3['nivel'] == null) kixikilaJson(),
            {...kixikilaJson(id: 'k-2'), 'nivel': 'primario'},
          ]),
        ),
      );
      expect(contar(servidor, '/kixikilas'), 1);
      expect(contar(servidor, '/me/capacidade'), 1);
      expect(servidor.consultas.where((c) => c.$2 == '/kixikilas').single.$3, {
        'compativeis': true,
        'limite': 30,
      });
      expect(find.text('Mercado terciário'), findsOneWidget);

      // Mudar de nível pede ao servidor só esse nível.
      await tester.tap(find.text('Nível'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Primário').last);
      await tester.pumpAndSettle();
      expect(contar(servidor, '/kixikilas'), 2);
      expect(servidor.consultas.last.$3, {
        'nivel': 'primario',
        'compativeis': true,
        'limite': 30,
      });
      expect(find.text('Mercado primário'), findsOneWidget);
      expect(find.text('Mercado terciário'), findsNothing);

      // Voltar a um filtro já visto (1 min de cache por combinação) não volta a pedir.
      await tester.tap(find.byTooltip('Filtrar por nível'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Todos os níveis').last);
      await tester.pumpAndSettle();
      expect(find.text('Mercado terciário'), findsOneWidget);
      expect(contar(servidor, '/kixikilas'), 2);

      // Trocar de separador e voltar usa o que já está em memória.
      await tester.tap(find.text('Carteira').last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Mercado').last);
      await tester.pumpAndSettle();
      expect(contar(servidor, '/kixikilas'), 2);
      expect(contar(servidor, '/me/capacidade'), 1);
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
          s.respostas['/kixikilas'] = (_) =>
              json(200, mercadoJson([kixikilaJson()]));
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
      const primario = FiltroMercado(nivel: NivelMercado.primario);
      expect(container.exists(mercadoListaProvider(primario)), isTrue);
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
        mercadoListaProvider(primario),
        mercadoListaProvider(const FiltroMercado()),
        capacidadeProvider,
        resumoCarteiraProvider,
        perfilProvider,
      ]) {
        expect(container.exists(provider), isFalse, reason: '$provider');
      }
      // O filtro volta ao valor inicial para quem entrar a seguir.
      expect(container.read(filtroMercadoProvider), const FiltroMercado());
      // Depois de sair, só o POST /auth/sair: nenhum ecrã voltou a pedir dados.
      expect(servidor.consultas.skip(antes).map((c) => c.$2), ['/auth/sair']);
    },
  );
}
