import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_banco/app.dart';
import 'package:kixi_banco/router.dart';
import 'package:kixi_core/kixi_core.dart';

class ServidorFalso implements HttpClientAdapter {
  final respostas = <String, ResponseBody Function()>{};
  final pedidos = <(String, Object?)>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions opcoes,
    Stream<Uint8List>? corpo,
    Future<void>? cancelar,
  ) async {
    pedidos.add((opcoes.path, opcoes.data));
    return respostas[opcoes.path]?.call() ??
        ResponseBody.fromString('{"code":"nao_existe"}', 404);
  }

  @override
  void close({bool force = false}) {}
}

ResponseBody json(int status, Object? corpo) => ResponseBody.fromString(
  corpo == null ? '' : jsonEncode(corpo),
  status,
  headers: {
    'content-type': ['application/json'],
  },
);

String tokenDe(String papel) {
  String parte(Map<String, Object?> m) =>
      base64Url.encode(utf8.encode(jsonEncode(m))).replaceAll('=', '');
  return '${parte({'alg': 'HS256'})}.'
      '${parte({'sub': 'o-1', 'papel': papel, 'banco': 'b-1'})}.x';
}

Future<(ServidorFalso, ArmazenamentoSessaoEmMemoria)> abrir(
  WidgetTester tester, {
  String? papel,
  Size tamanho = const Size(1440, 900),
}) async {
  tester.view.physicalSize = tamanho;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final servidor = ServidorFalso();
  final sessao = ArmazenamentoSessaoEmMemoria();
  if (papel != null) await sessao.guardar(acesso: tokenDe(papel), refresh: 'r');
  final dio = Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'))
    ..httpClientAdapter = servidor;
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        sessaoProvider.overrideWithValue(sessao),
        clienteApiProvider.overrideWithValue(
          ClienteApi(
            config: const KixiConfig(apiUrl: 'http://api.test'),
            sessao: sessao,
            dio: dio,
          ),
        ),
      ],
      child: const KixiBancoApp(),
    ),
  );
  await tester.pumpAndSettle();
  return (servidor, sessao);
}

Future<void> preencher(WidgetTester tester, String codigo) async {
  await tester.enterText(
    find.widgetWithText(TextField, 'E-mail institucional'),
    'carlos.mendes@bancobai.ao',
  );
  await tester.enterText(
    find.widgetWithText(TextField, 'Palavra-passe'),
    'frase-longa-segura',
  );
  await tester.enterText(
    find.widgetWithText(TextField, 'Código da aplicação autenticadora'),
    codigo,
  );
  await tester.pump();
}

void main() {
  testWidgets('sem sessão abre o B01, com o painel da marca na web', (
    tester,
  ) async {
    await abrir(tester);
    expect(find.text('Entrar'), findsWidgets);
    expect(find.text('Portal do Banco'), findsOneWidget);
    expect(find.bySemanticsLabel('Kixi Capital'), findsOneWidget);
  });

  testWidgets('no telemóvel mostra só o formulário', (tester) async {
    await abrir(tester, tamanho: const Size(390, 844));
    expect(find.text('Portal do Banco'), findsNothing);
    expect(find.text('E-mail institucional'), findsOneWidget);
  });

  testWidgets('TC-19: sem os 6 dígitos do código não se pode entrar', (
    tester,
  ) async {
    await abrir(tester);
    await preencher(tester, '391');
    final entrar = find.widgetWithText(FilledButton, 'Entrar');
    expect(tester.widget<FilledButton>(entrar).onPressed, isNull);
  });

  testWidgets('entra com e-mail, palavra-passe e TOTP', (tester) async {
    final (servidor, _) = await abrir(tester);
    servidor.respostas['/auth/operador/login'] = () => json(200, {
      'access_token': tokenDe('banco_analista'),
      'refresh_token': 'r-1',
    });
    await preencher(tester, '391702');
    await tester.tap(find.widgetWithText(FilledButton, 'Entrar'));
    await tester.pumpAndSettle();

    expect(servidor.pedidos.single.$2, {
      'email': 'carlos.mendes@bancobai.ao',
      'palavra_passe': 'frase-longa-segura',
      'codigo_totp': '391702',
    });
    expect(find.text('Portal do Banco'), findsOneWidget); // barra do shell
    expect(find.text('RF-BKO-01'), findsWidgets); // validações
  });

  testWidgets('código errado: erro genérico, sem dizer qual o campo', (
    tester,
  ) async {
    final (servidor, _) = await abrir(tester);
    servidor.respostas['/auth/operador/login'] = () =>
        json(401, {'code': 'credenciais_invalidas', 'status': 401});
    await preencher(tester, '000000');
    await tester.tap(find.widgetWithText(FilledButton, 'Entrar'));
    await tester.pumpAndSettle();
    expect(find.text('Os dados de acesso não estão certos.'), findsOneWidget);
  });

  testWidgets('operador da Kixi não entra no Portal do Banco', (tester) async {
    final (servidor, sessao) = await abrir(tester);
    servidor.respostas['/auth/operador/login'] = () => json(200, {
      'access_token': tokenDe('kixi_financeiro'),
      'refresh_token': 'r-1',
    });
    servidor.respostas['/auth/sair'] = () => json(204, null);
    await preencher(tester, '391702');
    await tester.tap(find.widgetWithText(FilledButton, 'Entrar'));
    await tester.pumpAndSettle();
    expect(
      find.text('Esta conta não tem acesso ao Portal do Banco.'),
      findsOneWidget,
    );
    expect(await sessao.tokenRefresh(), isNull);
  });

  testWidgets('com sessão navega e termina a sessão', (tester) async {
    final (servidor, _) = await abrir(tester, papel: 'banco_supervisor');
    servidor.respostas['/auth/sair'] = () => json(204, null);
    await tester.tap(find.text('Candidaturas').last);
    await tester.pumpAndSettle();
    expect(find.text('RF-CAN-04'), findsOneWidget);
    await tester.tap(find.byTooltip('Terminar sessão'));
    await tester.pumpAndSettle();
    expect(find.text('E-mail institucional'), findsOneWidget);
  });

  test('redirecionar protege o portal', () {
    const analista = AsyncData<Utilizador?>(
      Utilizador(id: 'o', papel: Papel.bancoAnalista),
    );
    const participante = AsyncData<Utilizador?>(
      Utilizador(id: 'u', papel: Papel.participante),
    );
    expect(
      redirecionar(const AsyncData(null), Uri.parse('/ciclos')),
      '/entrar',
    );
    expect(redirecionar(participante, Uri.parse('/ciclos')), '/entrar');
    expect(redirecionar(analista, Uri.parse('/entrar')), '/validacoes');
    expect(redirecionar(analista, Uri.parse('/ciclos')), isNull);
  });
}
