import 'package:go_router/go_router.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_app/router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'apoio.dart';

void main() {
  group('navegação conforme a sessão', () {
    testWidgets('sem sessão abre as boas-vindas (mockup 01)', (tester) async {
      await abrirApp(tester);
      expect(find.text('Abrir conta'), findsOneWidget);
      expect(find.text('Já tenho conta'), findsOneWidget);
      expect(find.bySemanticsLabel('Kixi Capital'), findsOneWidget);
    });

    testWidgets('com sessão abre o mercado e navega pelos separadores', (
      tester,
    ) async {
      await abrirApp(tester, papelComSessao: 'participante');
      expect(find.text('Kixi Capital'), findsOneWidget);
      await tester.tap(find.text('Carteira').last);
      await tester.pumpAndSettle();
      expect(find.text('RF-CAR-01'), findsOneWidget);
    });

    testWidgets('terminar sessão chama a API e volta às boas-vindas', (
      tester,
    ) async {
      final (servidor, sessao) = await abrirApp(
        tester,
        papelComSessao: 'participante',
      );
      servidor.respostas['/auth/sair'] = (_) => json(204, null);
      await tester.tap(find.text('Perfil').last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Terminar sessão'));
      await tester.pumpAndSettle();

      expect(servidor.pedidos.last.$1, '/auth/sair');
      expect(await sessao.tokenRefresh(), isNull);
      expect(find.text('Já tenho conta'), findsOneWidget);
    });
  });

  group('redirecionar', () {
    const participante = AsyncData<Utilizador?>(
      Utilizador(id: 'u', papel: Papel.participante),
    );
    const ninguem = AsyncData<Utilizador?>(null);
    const operador = AsyncData<Utilizador?>(
      Utilizador(id: 'o', papel: Papel.bancoAnalista),
    );

    test('protege as rotas privadas', () {
      expect(redirecionar(ninguem, Uri.parse('/carteira')), '/');
      expect(redirecionar(operador, Uri.parse('/carteira')), '/');
      expect(redirecionar(participante, Uri.parse('/carteira')), isNull);
    });

    test('com sessão, a entrada leva ao mercado', () {
      expect(redirecionar(participante, Uri.parse('/entrar')), '/mercado');
      expect(redirecionar(ninguem, Uri.parse('/registo/codigo')), isNull);
    });

    test('a verificação do e-mail abre com ou sem sessão', () {
      expect(redirecionar(ninguem, Uri.parse('/verificar-email')), isNull);
      expect(redirecionar(participante, Uri.parse('/verificar-email')), isNull);
    });

    test('enquanto carrega, espera e depois segue para o destino', () {
      const aCarregar = AsyncLoading<Utilizador?>();
      expect(
        redirecionar(aCarregar, Uri.parse('/carteira')),
        '/a-carregar?para=%2Fcarteira',
      );
      expect(
        redirecionar(participante, Uri.parse('/a-carregar?para=%2Fcarteira')),
        '/carteira',
      );
      expect(
        redirecionar(ninguem, Uri.parse('/a-carregar?para=%2Fcarteira')),
        '/',
      );
    });
  });

  testWidgets('a ligação do e-mail confirma o endereço', (tester) async {
    final (servidor, _) = await abrirApp(tester);
    servidor.respostas['/auth/email/verificar'] = (_) => json(204, null);
    final contexto = tester.element(find.text('Abrir conta'));
    GoRouter.of(contexto)
        .go('/verificar-email#token=abcdefghijklmnopqrstuvwxyz');
    await tester.pumpAndSettle();
    expect(find.text('E-mail confirmado'), findsOneWidget);
    expect(servidor.pedidos.last.$2['token'], 'abcdefghijklmnopqrstuvwxyz');
  });
}
