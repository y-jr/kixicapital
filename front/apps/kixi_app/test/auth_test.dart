import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoio.dart';

Future<void> escrever(WidgetTester tester, String rotulo, String texto) async {
  await tester.enterText(find.widgetWithText(TextField, rotulo), texto);
  await tester.pump();
}

/// As 3 caixas do mockup 05 ficam abaixo da área visível: desloca até cada uma.
Future<void> marcarConsentimentos(WidgetTester tester) async {
  for (final texto in [
    'partilha dos meus dados',
    'débito das contribuições',
    'Termos',
  ]) {
    final caixa = find.ancestor(
      of: find.textContaining(texto),
      matching: find.byType(CheckboxListTile),
    );
    await tester.ensureVisible(caixa);
    await tester.pumpAndSettle();
    await tester.tap(caixa);
    await tester.pump();
  }
}

Future<void> irParaEntrar(WidgetTester tester) async {
  await tester.tap(find.text('Já tenho conta'));
  await tester.pumpAndSettle();
}

void main() {
  group('entrar com 2FA (mockups 02 e 03, RF-AUT-03)', () {
    testWidgets('palavra-passe, código SMS e mercado', (tester) async {
      final (servidor, sessao) = await abrirApp(tester);
      servidor.respostas['/auth/login'] = (_) =>
          json(200, {'desafio_id': 'd-1', 'reenviar_em_segundos': 3});
      servidor.respostas['/auth/2fa'] = (_) => json(200, {
        'access_token': tokenDe('participante'),
        'refresh_token': 'r-1',
      });
      await irParaEntrar(tester);

      expect(find.text('Entrar na tua conta'), findsOneWidget);
      final continuar = find.widgetWithText(FilledButton, 'Continuar');
      expect(tester.widget<FilledButton>(continuar).onPressed, isNull);
      await escrever(tester, 'E-mail ou telefone', '923 555 121');
      await escrever(tester, 'Palavra-passe', 'frase-longa-segura');
      await tester.tap(continuar);
      await tester.pumpAndSettle();

      expect(find.text('Confirma que és tu'), findsOneWidget);
      expect(find.textContaining('+244 923 ••• 121'), findsOneWidget);
      expect(find.textContaining('Reenviar código em'), findsOneWidget);
      // A contagem acaba e aparece o botão de reenviar.
      await tester.pump(const Duration(seconds: 4));
      expect(find.text('Reenviar código'), findsOneWidget);

      await tester.enterText(find.byType(TextField), '482713');
      await tester.pumpAndSettle();

      expect(servidor.pedidos.firstWhere((p) => p.$1 == '/auth/2fa').$2, {
        'desafio_id': 'd-1',
        'codigo': '482713',
      });
      expect(await sessao.tokenRefresh(), 'r-1');
      expect(
        find.text('CAPACIDADE MENSAL DISPONÍVEL'),
        findsOneWidget,
      ); // mercado
    });

    testWidgets('credenciais erradas mostram uma mensagem genérica', (
      tester,
    ) async {
      final (servidor, _) = await abrirApp(tester);
      servidor.respostas['/auth/login'] = (_) =>
          json(401, {'code': 'credenciais_invalidas', 'status': 401});
      await irParaEntrar(tester);
      await escrever(tester, 'E-mail ou telefone', 'ana@exemplo.ao');
      await escrever(tester, 'Palavra-passe', 'errada');
      await tester.tap(find.text('Continuar'));
      await tester.pumpAndSettle();
      expect(find.text('Os dados de acesso não estão certos.'), findsOneWidget);
    });

    testWidgets('conta bloqueada diz quanto falta', (tester) async {
      final (servidor, _) = await abrirApp(tester);
      servidor.respostas['/auth/login'] = (_) => json(
        423,
        {'code': 'conta_bloqueada', 'status': 423},
        cabecalhos: {'retry-after': '840'},
      );
      await irParaEntrar(tester);
      await escrever(tester, 'E-mail ou telefone', 'ana@exemplo.ao');
      await escrever(tester, 'Palavra-passe', 'errada');
      await tester.tap(find.text('Continuar'));
      await tester.pumpAndSettle();
      expect(find.textContaining('daqui a 14 min'), findsOneWidget);
    });

    testWidgets('pelo e-mail não mostra um telefone que não conhece', (
      tester,
    ) async {
      final (servidor, _) = await abrirApp(tester);
      servidor.respostas['/auth/login'] = (_) =>
          json(200, {'desafio_id': 'd-1', 'reenviar_em_segundos': 1});
      await irParaEntrar(tester);
      await escrever(tester, 'E-mail ou telefone', 'ana@exemplo.ao');
      await escrever(tester, 'Palavra-passe', 'frase-longa-segura');
      await tester.tap(find.text('Continuar'));
      await tester.pumpAndSettle();
      expect(find.textContaining('telefone da tua conta'), findsOneWidget);
    });
  });

  group('abrir conta (mockups 04 e 05, RF-AUT-01, 06)', () {
    Future<void> preencherPasso1(WidgetTester tester) async {
      await escrever(tester, 'Nome completo', 'Joana Tchikuteni');
      await escrever(tester, 'Data de nascimento', '14031991');
      await escrever(tester, 'Telefone', '923 555 121');
      await escrever(tester, 'Bilhete de identidade', '004718263LA041');
      await escrever(tester, 'NIF', '5417000000');
      await escrever(tester, 'E-mail', 'joana@email.ao');
    }

    Future<void> abrirRegisto(WidgetTester tester) async {
      await tester.tap(find.text('Abrir conta'));
      await tester.pumpAndSettle();
    }

    testWidgets('valida o passo 1 antes de continuar', (tester) async {
      await abrirApp(tester);
      await abrirRegisto(tester);
      await tester.tap(find.text('Continuar'));
      await tester.pumpAndSettle();
      expect(find.text('Campo obrigatório'), findsWidgets);
      expect(find.text('1 de 2'), findsOneWidget);
    });

    testWidgets('dois passos, consentimentos e código do telefone', (
      tester,
    ) async {
      final (servidor, _) = await abrirApp(tester);
      servidor.respostas['/bancos'] = (_) => json(200, [
        {
          'id': 'b-1',
          'codigo': 'BAI',
          'nome': 'BAI — Banco Angolano de Investimentos',
        },
      ]);
      servidor.respostas['/auth/registo'] = (_) => json(201, {
        'utilizador_id': 'u-1',
        'desafio_id': 'd-9',
        'reenviar_em_segundos': 1,
      });
      servidor.respostas['/auth/otp/verificar'] = (_) => json(204, null);
      await abrirRegisto(tester);
      await preencherPasso1(tester);
      expect(find.text('14/03/1991'), findsOneWidget); // barras automáticas
      await tester.tap(find.text('Continuar'));
      await tester.pumpAndSettle();

      expect(find.text('2 de 2'), findsOneWidget);
      await tester.tap(
        find.byWidgetPredicate((w) => w is DropdownButtonFormField),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('BAI — Banco Angolano de Investimentos').last);
      await tester.pumpAndSettle();
      await escrever(tester, 'N.º da conta', '0040 0000 1234 5678 901');
      await escrever(tester, 'Palavra-passe', 'uma-frase-bem-longa');

      final criar = find.widgetWithText(FilledButton, 'Criar conta');
      expect(tester.widget<FilledButton>(criar).onPressed, isNull);
      await marcarConsentimentos(tester);
      expect(
        find.textContaining('partilha dos meus dados com o BAI'),
        findsOneWidget,
      );
      await tester.tap(criar);
      await tester.pumpAndSettle();

      final registo = servidor.pedidos
          .firstWhere((p) => p.$1 == '/auth/registo')
          .$2;
      expect(registo['data_nascimento'], '1991-03-14');
      expect(registo['banco_id'], 'b-1');
      expect(registo['aceita_termos_versao'], '1.0');
      expect(registo['aceita_partilha_com_banco'], isTrue);

      expect(find.textContaining('+244 923 ••• 121'), findsOneWidget);
      await tester.enterText(find.byType(TextField), '123456');
      await tester.pumpAndSettle();
      expect(find.text('Entrar na tua conta'), findsOneWidget);
      expect(find.textContaining('Conta criada'), findsOneWidget);
    });

    testWidgets('erro de um campo do passo 1 volta ao passo 1', (tester) async {
      final (servidor, _) = await abrirApp(tester);
      servidor.respostas['/bancos'] = (_) => json(200, [
        {'id': 'b-1', 'codigo': 'BAI', 'nome': 'BAI'},
      ]);
      servidor.respostas['/auth/registo'] = (_) => json(422, {
        'code': 'idade_minima',
        'detail': 'É preciso ter pelo menos 18 anos.',
      });
      await abrirRegisto(tester);
      await preencherPasso1(tester);
      await tester.tap(find.text('Continuar'));
      await tester.pumpAndSettle();
      await tester.tap(
        find.byWidgetPredicate((w) => w is DropdownButtonFormField),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('BAI').last);
      await tester.pumpAndSettle();
      await escrever(tester, 'N.º da conta', '00400000123');
      await escrever(tester, 'Palavra-passe', 'uma-frase-bem-longa');
      await marcarConsentimentos(tester);
      await tester.tap(find.text('Criar conta'));
      await tester.pumpAndSettle();

      expect(find.text('1 de 2'), findsOneWidget);
      expect(find.text('É preciso ter pelo menos 18 anos.'), findsOneWidget);
    });
  });

  testWidgets('recuperar palavra-passe (RF-AUT-04, sem mockup)', (
    tester,
  ) async {
    final (servidor, _) = await abrirApp(tester);
    servidor.respostas['/auth/recuperar'] = (_) =>
        json(202, {'desafio_id': 'd-r', 'reenviar_em_segundos': 1});
    servidor.respostas['/auth/recuperar/concluir'] = (_) => json(204, null);
    await irParaEntrar(tester);
    await tester.tap(find.text('Recuperar palavra-passe'));
    await tester.pumpAndSettle();
    await escrever(tester, 'E-mail ou telefone', '923555121');
    await tester.tap(find.text('Enviar código'));
    await tester.pumpAndSettle();

    expect(find.text('Nova palavra-passe'), findsWidgets);
    await tester.enterText(find.byType(TextField).first, '654321');
    await escrever(tester, 'Nova palavra-passe', 'outra-frase-bem-longa');
    await tester.tap(find.text('Confirmar'));
    await tester.pumpAndSettle();

    expect(servidor.pedidos.last.$2, {
      'desafio_id': 'd-r',
      'codigo': '654321',
      'nova_palavra_passe': 'outra-frase-bem-longa',
    });
    expect(find.textContaining('Palavra-passe alterada'), findsOneWidget);
  });
}
