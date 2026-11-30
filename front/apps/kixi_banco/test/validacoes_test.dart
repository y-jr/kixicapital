import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoio.dart';

Map<String, dynamic> linha({
  String id = 'v-1',
  String estado = 'pendente',
  int? salario,
}) => {
  'id': id,
  'cliente': 'Joana Tchikuteni',
  'bi_mascarado': '00••••••LA041',
  'conta_mascarada': '0040 •••• 8901',
  'salario_validado': salario,
  'pedido_em': '2026-10-28T14:02:00Z',
  'prazo_decisao': '2099-10-30',
  'estado': estado,
};

Map<String, dynamic> detalhe({String estado = 'pendente'}) => {
  'id': 'v-1',
  'estado': estado,
  'pedido_em': '2026-10-28T14:02:00Z',
  'prazo_decisao': '2026-10-30',
  'cliente': {
    'nome_completo': 'Joana Tchikuteni',
    'data_nascimento': estado == 'pendente' ? '1991-03-14' : null,
    'bilhete_identidade': estado == 'pendente'
        ? '004718263LA041'
        : '00••••••LA041',
    'nif': estado == 'pendente' ? '5417000000' : null,
    'numero_conta': estado == 'pendente'
        ? '00400000123456789'
        : '0040 •••• 6789',
    'completos': estado == 'pendente',
  },
  'salario_validado': estado == 'aprovada' ? 85000000 : null,
  'titularidade_confirmada': null,
  'credito_regular': null,
  'motivo': null,
  'decidido_em': estado == 'pendente' ? null : '2026-10-29T10:00:00Z',
  'expira_em': estado == 'aprovada' ? '2027-10-29T10:00:00Z' : null,
  'limites_por_nivel': {
    'terciario': '0.30',
    'secundario': '0.40',
    'primario': '0.50',
  },
  'validade_meses': 12,
};

void main() {
  testWidgets('B03: fila com dados mascarados e filtros', (tester) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'banco_analista',
      respostas: {
        '/banco/validacoes': () => json(200, [linha()]),
      },
    );
    await tester.tap(find.text('Aprovadas'));
    await tester.pumpAndSettle();
    await tester.tap(find.textContaining('Pendentes'));
    await tester.pumpAndSettle();

    expect(find.text('Joana Tchikuteni'), findsOneWidget);
    expect(find.text('00••••••LA041'), findsOneWidget);
    expect(find.text('0040 •••• 8901'), findsOneWidget);
    expect(find.text('Por validar'), findsOneWidget);
    expect(find.text('Pendentes · 1'), findsOneWidget);
    final filtros = servidor.pedidos
        .where((p) => p.$1 == '/banco/validacoes')
        .map((p) => p.$3['estado']);
    expect(filtros, containsAllInOrder(['pendente', 'aprovada', 'pendente']));
  });

  testWidgets('B04: capacidade resultante e aprovação em cêntimos', (
    tester,
  ) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'banco_analista',
      respostas: {
        '/banco/validacoes': () => json(200, [linha()]),
        '/banco/validacoes/v-1': () => json(200, detalhe()),
        '/banco/validacoes/v-1/decisao': () => json(204, null),
      },
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Joana Tchikuteni'));
    await tester.pumpAndSettle();

    expect(find.text('004718263LA041'), findsOneWidget);
    expect(find.textContaining('registado na auditoria'), findsOneWidget);
    final aprovar = find.widgetWithText(FilledButton, 'Aprovar cliente');
    expect(tester.widget<FilledButton>(aprovar).onPressed, isNull);

    await tester.enterText(
      find.widgetWithText(TextField, 'Salário mensal líquido validado'),
      '850.000,00',
    );
    await tester.pump();
    expect(find.text('255.000,00 Kz'), findsOneWidget);
    expect(find.text('340.000,00 Kz'), findsOneWidget);
    expect(find.text('425.000,00 Kz'), findsOneWidget);
    expect(find.text('Terciário · 30%'), findsOneWidget);
    // Ainda falta confirmar as verificações.
    expect(tester.widget<FilledButton>(aprovar).onPressed, isNull);
    await tester.tap(find.text('Titular da conta corresponde ao BI'));
    await tester.tap(find.text('Sem incumprimentos registados'));
    await tester.pump();
    await tester.ensureVisible(aprovar);
    await tester.tap(aprovar);
    await tester.pumpAndSettle();

    final decisao = servidor.pedidos.firstWhere(
      (p) => p.$1 == '/banco/validacoes/v-1/decisao',
    );
    expect(decisao.$2, {
      'aprovado': true,
      'salario_mensal_liquido': 85000000,
      'titularidade_confirmada': true,
      'credito_regular': true,
    });
    expect(find.text('Cliente aprovado.'), findsOneWidget);
    expect(find.text('Validações de clientes'), findsOneWidget);
  });

  testWidgets('B04: rejeitar exige o motivo', (tester) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'banco_analista',
      respostas: {
        '/banco/validacoes': () => json(200, [linha()]),
        '/banco/validacoes/v-1': () => json(200, detalhe()),
        '/banco/validacoes/v-1/decisao': () => json(204, null),
      },
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Joana Tchikuteni'));
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.widgetWithText(OutlinedButton, 'Rejeitar'));
    await tester.tap(find.widgetWithText(OutlinedButton, 'Rejeitar'));
    await tester.pumpAndSettle();
    final confirmar = find.widgetWithText(FilledButton, 'Rejeitar');
    expect(tester.widget<FilledButton>(confirmar).onPressed, isNull);
    await tester.enterText(
      find.widgetWithText(TextField, 'Motivo'),
      'A conta não é uma conta-salário.',
    );
    await tester.pump();
    await tester.tap(confirmar);
    await tester.pumpAndSettle();

    final decisao = servidor.pedidos.firstWhere(
      (p) => p.$1 == '/banco/validacoes/v-1/decisao',
    );
    expect(decisao.$2, {
      'aprovado': false,
      'motivo': 'A conta não é uma conta-salário.',
    });
  });

  testWidgets('B04: pedido decidido mostra dados mascarados e revalidação', (
    tester,
  ) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'banco_supervisor',
      respostas: {
        '/banco/validacoes': () =>
            json(200, [linha(estado: 'aprovada', salario: 85000000)]),
        '/banco/validacoes/v-1': () => json(200, detalhe(estado: 'aprovada')),
        '/banco/validacoes/v-1/revalidar': () =>
            json(201, {'id': 'v-2', 'prazo_decisao': '2026-11-03'}),
      },
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Joana Tchikuteni'));
    await tester.pumpAndSettle();

    expect(find.textContaining('dados aparecem mascarados'), findsOneWidget);
    expect(find.text('Salário validado: 850.000,00 Kz'), findsOneWidget);
    await tester.ensureVisible(find.text('Pedir revalidação'));
    await tester.tap(find.text('Pedir revalidação'));
    await tester.pumpAndSettle();
    expect(servidor.pedidos.last.$1, '/banco/validacoes');
    expect(find.text('Nova validação pedida.'), findsOneWidget);
  });
}
