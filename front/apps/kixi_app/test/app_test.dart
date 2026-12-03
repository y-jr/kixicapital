import 'package:flutter/material.dart';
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
      expect(find.text('COMPROMETIDO POR MÊS'), findsOneWidget);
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
      await tester.scrollUntilVisible(
        find.text('Terminar sessão'),
        300,
        scrollable: find.byType(Scrollable).first,
      );
      await tocarVisivel(tester, find.text('Terminar sessão'));

      expect(servidor.pedidos.map((p) => p.$1), contains('/auth/sair'));
      expect(await sessao.tokenRefresh(), isNull);
      expect(find.text('Já tenho conta'), findsOneWidget);
    });
  });

  group('web: sessão no cookie HttpOnly', () {
    testWidgets('recarregar recupera a sessão; sair chama /auth/sair', (
      tester,
    ) async {
      final (servidor, sessao) = await abrirApp(
        tester,
        papelComSessao: 'participante',
        web: true,
        preparar: (s) {
          s.respostas['/auth/refresh'] = (_) =>
              json(200, {'access_token': tokenDe('participante')});
          s.respostas['/auth/sair'] = (_) => json(204, null);
        },
      );
      // Sem nada guardado: a sessão veio do cookie e abre o mercado.
      expect(servidor.pedidos.first.$1, '/auth/refresh');
      expect(find.text('Kixi Capital'), findsOneWidget);
      expect(await sessao.tokenRefresh(), isNull);

      await tester.tap(find.text('Perfil').last);
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.text('Terminar sessão'),
        300,
        scrollable: find.byType(Scrollable).first,
      );
      await tocarVisivel(tester, find.text('Terminar sessão'));
      final sair = servidor.pedidos.lastWhere((p) => p.$1 == '/auth/sair');
      expect(sair.$2, isEmpty);
      expect(await sessao.tokenAcesso(), isNull);
      expect(find.text('Já tenho conta'), findsOneWidget);
    });

    testWidgets('sem cookie abre as boas-vindas', (tester) async {
      await abrirApp(
        tester,
        web: true,
        preparar: (s) =>
            s.respostas['/auth/refresh'] = (_) =>
                json(401, {'code': 'sessao_invalida', 'status': 401}),
      );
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

    test('com sessão, a entrada passa pelo início', () {
      expect(redirecionar(participante, Uri.parse('/entrar')), '/inicio');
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

  group('validação bancária (mockup 06, RF-ONB-05)', () {
    Future<void> entrarCom(
      WidgetTester tester,
      Map<String, dynamic> perfil,
    ) async {
      final (servidor, _) = await abrirApp(tester);
      servidor.respostas['/me'] = (_) => json(200, perfil);
      servidor.respostas['/auth/login'] = (_) =>
          json(200, {'desafio_id': 'd', 'reenviar_em_segundos': 1});
      servidor.respostas['/auth/2fa'] = (_) => json(200, {
        'access_token': tokenDe('participante'),
        'refresh_token': 'r',
      });
      await tester.tap(find.text('Já tenho conta'));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.widgetWithText(TextField, 'E-mail ou telefone'),
        'joana@email.ao',
      );
      await tester.enterText(
        find.widgetWithText(TextField, 'Palavra-passe'),
        'frase-longa-segura',
      );
      await tester.pump();
      await tester.tap(find.text('Continuar'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), '123456');
      await tester.pumpAndSettle();
    }

    testWidgets('pendente: espera pelo banco, com o prazo', (tester) async {
      await entrarCom(tester, perfilJson(estado: 'pendente'));
      expect(find.text('Estamos à espera do BAI'), findsOneWidget);
      expect(find.textContaining('Prazo até 30/10/2026'), findsOneWidget);
      await tester.tap(find.text('Ver o mercado'));
      await tester.pumpAndSettle();
      expect(find.text('CAPACIDADE MENSAL DISPONÍVEL'), findsOneWidget);
    });

    testWidgets('rejeitada: mostra o motivo (sem mockup)', (tester) async {
      await entrarCom(
        tester,
        perfilJson(
          estado: 'rejeitada',
          motivo: 'A conta não é uma conta-salário.',
        ),
      );
      expect(find.text('O BAI não validou a conta'), findsOneWidget);
      expect(
        find.text('Motivo: A conta não é uma conta-salário.'),
        findsOneWidget,
      );
    });

    testWidgets('aprovada: vai direto ao mercado', (tester) async {
      await entrarCom(tester, perfilJson());
      expect(find.text('CAPACIDADE MENSAL DISPONÍVEL'), findsOneWidget);
    });

    testWidgets('perfil mostra a validação e o salário (mockup 16)', (
      tester,
    ) async {
      await abrirApp(tester, papelComSessao: 'participante');
      await tester.tap(find.text('Perfil').last);
      await tester.pumpAndSettle();
      expect(find.text('Validada pelo BAI'), findsOneWidget);
      expect(find.text('850.000,00 Kz'), findsOneWidget);
      expect(find.text('BAI 0040 •••• 8901'), findsOneWidget);
      expect(find.text('até 29/10/2027'), findsOneWidget);
    });
  });
}
