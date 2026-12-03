import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoio.dart';

Map<String, dynamic> candidatura({
  String id = 'c-1',
  String cliente = 'Joana Tchikuteni',
  int compromisso = 25000000,
  String estado = 'em_analise',
}) => {
  'id': id,
  'cliente': cliente,
  'salario_validado': 85000000,
  'kixikila_id': 'k-1',
  'referencia': 'K-1045',
  'banco_criador': 'BPC',
  'nivel': 'terciario',
  'meses': 6,
  'contribuicao_mensal': 10000000,
  'compromisso_global': compromisso,
  'limite': 25500000,
  'prazo': '2099-11-03T23:59:59+01:00',
  'estado': estado,
  'motivo_codigo': null,
  'decidido_em': null,
};

/// Na fonte dos testes cada letra ocupa um quadrado: a tabela fica mais larga do que no
/// browser e as ações saem do ecrã. Desloca a tabela até ao botão.
Future<void> tocar(WidgetTester tester, Finder botao) async {
  await tester.ensureVisible(botao);
  await tester.pumpAndSettle();
  await tester.tap(botao);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('B05: fila com o compromisso global e aprovação', (tester) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'banco_analista',
      em: '/candidaturas',
      respostas: {
        '/banco/candidaturas': () => json(200, [candidatura()]),
        '/banco/candidaturas/c-1/decisao': () =>
            json(200, candidatura(estado: 'aprovada')),
      },
    );
    expect(find.text('Joana Tchikuteni'), findsOneWidget);
    expect(find.text('Salário 850.000,00 Kz'), findsOneWidget);
    expect(find.text('K-1045 · BPC'), findsOneWidget);
    expect(find.text('Terciário · 6 meses'), findsOneWidget);
    // Mockup B05: "250.000,00 de 255.000,00 · 98%".
    expect(find.text('250.000,00 de 255.000,00'), findsOneWidget);
    expect(find.text('98%'), findsOneWidget);
    expect(find.text('Pendentes · 1'), findsOneWidget);

    await tocar(tester, find.widgetWithText(FilledButton, 'Aprovar'));
    final decisao = servidor.pedidos.firstWhere(
      (p) => p.$1 == '/banco/candidaturas/c-1/decisao',
    );
    expect(decisao.$2, {'aprovado': true});
    expect(find.textContaining('aprovada'), findsOneWidget);
  });

  testWidgets('B06: rejeitar exige o motivo e envia a mensagem', (
    tester,
  ) async {
    final (servidor, _) = await abrir(
      tester,
      papel: 'banco_analista',
      em: '/candidaturas',
      respostas: {
        '/banco/candidaturas': () => json(200, [candidatura()]),
        '/banco/candidaturas/c-1/decisao': () =>
            json(200, candidatura(estado: 'rejeitada')),
      },
    );
    await tocar(tester, find.widgetWithText(OutlinedButton, 'Rejeitar'));
    expect(find.text('Rejeitar candidatura'), findsWidgets);
    expect(find.text('K-1045 · BPC · 100.000,00 Kz/mês'), findsOneWidget);
    final rejeitar = find.widgetWithText(FilledButton, 'Rejeitar candidatura');
    expect(tester.widget<FilledButton>(rejeitar).onPressed, isNull);

    // "Outro" pede a mensagem.
    await tester.tap(find.text('Outro'));
    await tester.pump();
    expect(tester.widget<FilledButton>(rejeitar).onPressed, isNull);
    await tester.tap(find.text('Situação de crédito'));
    await tester.pump();
    await tester.enterText(
      find.widgetWithText(TextField, 'Mensagem para o cliente'),
      'Contacte o seu gestor de conta.',
    );
    await tester.pump();
    await tester.tap(rejeitar);
    await tester.pumpAndSettle();

    final pedido = servidor.pedidos.firstWhere(
      (p) => p.$1 == '/banco/candidaturas/c-1/decisao',
    );
    final corpo = pedido.$2 is String
        ? jsonDecode(pedido.$2! as String)
        : pedido.$2;
    expect(corpo, {
      'aprovado': false,
      'motivo_codigo': 'situacao_de_credito',
      'mensagem': 'Contacte o seu gestor de conta.',
    });
    expect(find.text('Rejeitar candidatura'), findsNothing); // diálogo fechado
  });

  testWidgets('B05: erro da API aparece (validação caducada)', (tester) async {
    await abrir(
      tester,
      papel: 'banco_analista',
      em: '/candidaturas',
      respostas: {
        '/banco/candidaturas': () => json(200, [candidatura()]),
        '/banco/candidaturas/c-1/decisao': () =>
            json(409, {'code': 'validacao_caducada', 'status': 409}),
      },
    );
    await tocar(tester, find.widgetWithText(FilledButton, 'Aprovar'));
    expect(find.textContaining('só é possível rejeitar'), findsOneWidget);
  });

  testWidgets('B02: painel com as filas e os prazos', (tester) async {
    await abrir(
      tester,
      papel: 'banco_supervisor',
      em: '/painel',
      respostas: {
        '/banco/painel': () => json(200, {
          'validacoes_pendentes': 7,
          'candidaturas_pendentes': 4,
          'clientes_ativos': 58,
          'prazos': [
            {
              'tipo': 'candidatura',
              'id': 'c-1',
              'cliente': 'Joana Tchikuteni',
              'referencia': 'K-1045',
              'pedido_em': '2026-10-29T10:00:00Z',
              'prazo': '2099-11-03',
            },
          ],
          'contribuicoes_mes': {
            'total': 0,
            'creditadas': 0,
            'em_falta': 0,
            'valor': 0,
          },
          'proximo_ciclo': null,
        }),
      },
    );
    expect(find.text('7'), findsOneWidget);
    expect(find.text('Candidaturas pendentes'), findsOneWidget);
    expect(find.text('58'), findsOneWidget);
    expect(
      find.text('Candidatura · Joana Tchikuteni · K-1045'),
      findsOneWidget,
    );
    await tester.tap(find.text('Candidaturas pendentes'));
    await tester.pumpAndSettle();
    expect(
      find.text('Clientes do banco que pediram para entrar numa kixikila.'),
      findsOneWidget,
    );
  });
}
