import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_banco/app.dart';
import 'package:kixi_banco/router.dart';

import 'apoio.dart';

/// RF-BKO-07: o operador do banco convidado abre `/convite#token=…` sem sessão.
void main() {
  testWidgets('Convite do Portal do Banco: abre sem sessão e aceita', (
    tester,
  ) async {
    final (servidor, _) = await abrir(
      tester,
      respostas: {
        '/auth/convite/abrir': () => json(200, {
          'nome': 'Carlos Mendes',
          'email': 'carlos.mendes@bancobai.ao',
          'otpauth_uri':
              'otpauth://totp/Kixi:carlos?secret=JBSWY3DPEHPK3PXP&issuer=Kixi',
          'expira_em': '2026-10-30T10:00:00Z',
        }),
        '/auth/convite/aceitar': () => json(204, null),
      },
    );
    ProviderScope.containerOf(tester.element(find.byType(KixiBancoApp)))
        .read(routerProvider)
        .go('/convite#token=tok-123456789012345678');
    await tester.pumpAndSettle();

    expect(find.text('Olá, Carlos Mendes'), findsOneWidget);
    expect(find.textContaining('Portal do Banco'), findsOneWidget);
    await tester.enterText(
      find.widgetWithText(TextField, 'Palavra-passe'),
      'frase-longa-segura',
    );
    await tester.enterText(
      find.widgetWithText(TextField, 'Repetir a palavra-passe'),
      'frase-longa-segura',
    );
    await tester.enterText(
      find.widgetWithText(TextField, 'Código da aplicação autenticadora'),
      '111222',
    );
    await tester.pump();
    await tester.tap(find.text('Configurar acesso'));
    await tester.pumpAndSettle();
    expect(find.text('Acesso configurado'), findsOneWidget);
    expect(
      servidor.pedidos.map((p) => p.$1),
      contains('/auth/convite/aceitar'),
    );
  });
}
