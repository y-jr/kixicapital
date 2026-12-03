import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_core/kixi_core.dart';

/// Servidor falso: responde por caminho e regista os pedidos.
class ServidorFalso implements HttpClientAdapter {
  ServidorFalso(this.respostas);

  final Map<String, ResponseBody Function(RequestOptions)> respostas;
  final pedidos = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions opcoes,
    Stream<Uint8List>? corpo,
    Future<void>? cancelar,
  ) async {
    pedidos.add(opcoes);
    await Future<void>.delayed(const Duration(milliseconds: 5));
    final resposta = respostas[opcoes.path];
    if (resposta == null) return json(404, {'code': 'nao_existe'});
    return resposta(opcoes);
  }

  @override
  void close({bool force = false}) {}
}

ResponseBody json(
  int status,
  Object corpo, {
  Map<String, String>? cabecalhos,
}) => ResponseBody.fromString(
  jsonEncode(corpo),
  status,
  headers: {
    'content-type': ['application/json'],
    for (final c in (cabecalhos ?? {}).entries) c.key: [c.value],
  },
);

String token(String papel, {String sub = 'u-1', String? banco}) {
  String parte(Map<String, Object?> m) =>
      base64Url.encode(utf8.encode(jsonEncode(m))).replaceAll('=', '');
  return '${parte({'alg': 'HS256'})}.'
      '${parte({'sub': sub, 'papel': papel, 'banco': banco})}.assinatura';
}

(ClienteApi, ServicoAutenticacao, ArmazenamentoSessaoEmMemoria) montar(
  ServidorFalso servidor, {
  bool web = false,
}) {
  final sessao = ArmazenamentoSessaoEmMemoria();
  final dio = Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'))
    ..httpClientAdapter = servidor;
  final api = ClienteApi(
    config: KixiConfig(apiUrl: 'http://api.test', refreshEmCookie: web),
    sessao: sessao,
    dio: dio,
  );
  return (api, ServicoAutenticacao(api, sessao), sessao);
}

void main() {
  test('login em dois passos guarda os tokens e identifica o papel', () async {
    final servidor = ServidorFalso({
      '/auth/login': (_) =>
          json(200, {'desafio_id': 'd-1', 'reenviar_em_segundos': 60}),
      '/auth/2fa': (_) => json(200, {
        'access_token': token('participante'),
        'refresh_token': 'r-1',
      }),
    });
    final (_, auth, sessao) = montar(servidor);

    final desafio = await auth.entrar('923555121', 'frase-longa-segura');
    expect(desafio.id, 'd-1');
    final utilizador = await auth.confirmarCodigo(desafio.id, '123456');

    expect(utilizador.papel, Papel.participante);
    expect(await sessao.tokenRefresh(), 'r-1');
    // Os pedidos de autenticação não levam token.
    expect(servidor.pedidos.first.headers['Authorization'], isNull);
  });

  test('erros da API trazem o código, os campos e o Retry-After', () async {
    final servidor = ServidorFalso({
      '/auth/login': (_) => json(
        423,
        {'status': 423, 'code': 'conta_bloqueada', 'title': 'x'},
        cabecalhos: {'retry-after': '600'},
      ),
      '/auth/registo': (_) => json(422, {
        'code': 'dados_invalidos',
        'campos': [
          {'campo': 'telefone', 'erro': 'string_too_short'},
        ],
      }),
    });
    final (_, auth, _) = montar(servidor);

    final bloqueio = await auth
        .entrar('x', 'y')
        .then<ProblemaApi?>(
          (_) => null,
          onError: (Object e) => e as ProblemaApi,
        );
    expect(bloqueio!.codigo, 'conta_bloqueada');
    expect(bloqueio.repetirEm, const Duration(minutes: 10));
    expect(textoErro(bloqueio), contains('10 min'));

    final invalido = await auth
        .pedirRecuperacao('x')
        .then<ProblemaApi?>(
          (_) => null,
          onError: (Object e) => e as ProblemaApi,
        );
    expect(invalido!.status, 404);
  });

  test('pedidos com 401 em simultâneo fazem uma só renovação', () async {
    // O backend trata dois refresh em paralelo como reutilização e termina a sessão.
    var renovacoes = 0;
    final servidor = ServidorFalso({
      '/auth/refresh': (_) {
        renovacoes++;
        return json(200, {
          'access_token': 'novo',
          'refresh_token': 'r-$renovacoes',
        });
      },
      '/kixikilas': (o) => o.headers['Authorization'] == 'Bearer novo'
          ? json(200, ['ok'])
          : json(401, {'code': 'sessao_invalida'}),
    });
    final (api, _, sessao) = montar(servidor);
    await sessao.guardar(acesso: 'expirado', refresh: 'r-0');

    final respostas = await Future.wait([
      for (var i = 0; i < 3; i++) api.obter<List<dynamic>>('/kixikilas'),
    ]);

    expect(respostas, everyElement(['ok']));
    expect(renovacoes, 1);
    expect(await sessao.tokenRefresh(), 'r-1');
  });

  test('refresh recusado termina a sessão e avisa a app', () async {
    final servidor = ServidorFalso({
      '/auth/refresh': (_) => json(401, {'code': 'sessao_invalida'}),
      '/kixikilas': (_) => json(401, {'code': 'sessao_invalida'}),
    });
    final (api, _, sessao) = montar(servidor);
    var terminou = false;
    api.aoTerminarSessao = () => terminou = true;
    await sessao.guardar(acesso: 'expirado', refresh: 'revogado');

    await expectLater(
      api.obter<List<dynamic>>('/kixikilas'),
      throwsA(isA<ProblemaApi>().having((p) => p.status, 'status', 401)),
    );
    expect(terminou, isTrue);
    expect(await sessao.tokenRefresh(), isNull);
  });

  test('sair chama a API e apaga os tokens mesmo sem rede', () async {
    final servidor = ServidorFalso({});
    final (_, auth, sessao) = montar(servidor);
    await sessao.guardar(acesso: 'a', refresh: 'r');
    await expectLater(auth.sair(), throwsA(isA<ProblemaApi>()));
    expect(await sessao.tokenRefresh(), isNull);
    expect(servidor.pedidos.single.path, '/auth/sair');
  });

  test('token mal formado não abre sessão', () {
    expect(Utilizador.doToken('lixo'), isNull);
    expect(
      Utilizador.doToken(token('kixi_financeiro'))!.papel,
      Papel.kixiFinanceiro,
    );
  });

  test('o token nunca vai para outro host', () async {
    final servidor = ServidorFalso({
      '/kixikilas': (_) => json(200, []),
      'https://minio.exemplo/ficheiro.pdf': (_) => json(200, []),
    });
    final (api, _, sessao) = montar(servidor);
    await sessao.guardar(acesso: 'segredo', refresh: 'r');
    await api.obter<List<dynamic>>('/kixikilas');
    await api.obter<List<dynamic>>('https://minio.exemplo/ficheiro.pdf');
    expect(servidor.pedidos[0].headers['Authorization'], 'Bearer segredo');
    expect(servidor.pedidos[1].headers['Authorization'], isNull);
  });

  test('erro do servidor na renovação não termina a sessão', () async {
    final servidor = ServidorFalso({
      '/auth/refresh': (_) => json(503, {'code': 'indisponivel'}),
      '/kixikilas': (_) => json(401, {'code': 'sessao_invalida'}),
    });
    final (api, _, sessao) = montar(servidor);
    await sessao.guardar(acesso: 'expirado', refresh: 'r-0');
    await expectLater(
      api.obter<List<dynamic>>('/kixikilas'),
      throwsA(isA<ProblemaApi>()),
    );
    expect(await sessao.tokenRefresh(), 'r-0');
  });

  test('se outra renovação já trocou o token, repete sem renovar', () async {
    var renovacoes = 0;
    final servidor = ServidorFalso({
      '/auth/refresh': (_) {
        renovacoes++;
        return json(200, {'access_token': 'x', 'refresh_token': 'y'});
      },
      '/kixikilas': (o) => o.headers['Authorization'] == 'Bearer novo'
          ? json(200, ['ok'])
          : json(401, {'code': 'sessao_invalida'}),
    });
    final (api, _, sessao) = montar(servidor);
    await sessao.guardar(acesso: 'velho', refresh: 'r-0');
    final pedido = api.obter<List<dynamic>>('/kixikilas');
    // Enquanto o pedido está no ar, outra parte da app renova a sessão.
    await sessao.guardar(acesso: 'novo', refresh: 'r-1');
    expect(await pedido, ['ok']);
    expect(renovacoes, 0);
  });

  group('móvel: o refresh vai no corpo e fica no armazenamento seguro', () {
    test(
      'sem X-Kixi-Cliente nem credenciais; refresh e sair com corpo',
      () async {
        final servidor = ServidorFalso({
          '/auth/2fa': (_) => json(200, {
            'access_token': token('participante'),
            'refresh_token': 'r-1',
          }),
          '/auth/refresh': (_) =>
              json(200, {'access_token': 'novo', 'refresh_token': 'r-2'}),
          '/kixikilas': (o) => o.headers['Authorization'] == 'Bearer novo'
              ? json(200, ['ok'])
              : json(401, {'code': 'sessao_invalida'}),
          '/auth/sair': (_) => json(204, {}),
        });
        final (api, auth, sessao) = montar(servidor);
        await auth.confirmarCodigo('d-1', '123456');
        expect(await sessao.tokenRefresh(), 'r-1');
        expect(await api.obter<List<dynamic>>('/kixikilas'), ['ok']);
        final refresh = servidor.pedidos.firstWhere(
          (p) => p.path == '/auth/refresh',
        );
        expect(refresh.data, {'refresh_token': 'r-1'});
        expect(await sessao.tokenRefresh(), 'r-2');
        await auth.sair();
        final sair = servidor.pedidos.last;
        expect(sair.path, '/auth/sair');
        expect(sair.data, {'refresh_token': 'r-2'});
        for (final p in servidor.pedidos) {
          expect(p.headers[ContratoSessaoWeb.cabecalhoCliente], isNull);
          expect(p.extra[ContratoSessaoWeb.extraComCredenciais], isNull);
        }
      },
    );
  });

  group('web: o refresh vive num cookie HttpOnly (ContratoSessaoWeb)', () {
    bool marcadoWeb(RequestOptions p) =>
        p.headers[ContratoSessaoWeb.cabecalhoCliente] == 'web' &&
        p.extra[ContratoSessaoWeb.extraComCredenciais] == true;

    test(
      'o login não grava o refresh token, mesmo que venha no JSON',
      () async {
        final servidor = ServidorFalso({
          '/auth/login': (_) =>
              json(200, {'desafio_id': 'd-1', 'reenviar_em_segundos': 60}),
          '/auth/2fa': (_) => json(200, {
            'access_token': token('participante'),
            'refresh_token': 'nao-devia-vir',
          }),
          '/auth/operador/login': (_) => json(200, {
            'access_token': token('banco_analista'),
            'refresh_token': null,
          }),
        });
        final (_, auth, sessao) = montar(servidor, web: true);
        await auth.entrar('923555121', 'frase-longa-segura');
        final u = await auth.confirmarCodigo('d-1', '123456');
        expect(u.papel, Papel.participante);
        expect(await sessao.tokenRefresh(), isNull);
        expect(await sessao.tokenAcesso(), token('participante'));

        await auth.entrarOperador('a@banco.ao', 'frase-longa-segura', '123456');
        expect(await sessao.tokenRefresh(), isNull);
        // Todos os pedidos de autenticação levam o cabeçalho e as credenciais.
        expect(servidor.pedidos, everyElement(predicate(marcadoWeb)));
      },
    );

    test('a renovação vai sem corpo, pelo cookie', () async {
      var renovacoes = 0;
      final servidor = ServidorFalso({
        '/auth/refresh': (_) {
          renovacoes++;
          return json(200, {'access_token': 'novo'});
        },
        '/kixikilas': (o) => o.headers['Authorization'] == 'Bearer novo'
            ? json(200, ['ok'])
            : json(401, {'code': 'sessao_invalida'}),
        'https://minio.exemplo/f.pdf': (_) => json(200, []),
      });
      final (api, _, sessao) = montar(servidor, web: true);
      await sessao.guardar(acesso: 'expirado');

      final respostas = await Future.wait([
        for (var i = 0; i < 3; i++) api.obter<List<dynamic>>('/kixikilas'),
      ]);
      expect(respostas, everyElement(['ok']));
      expect(renovacoes, 1);
      final refresh = servidor.pedidos.firstWhere(
        (p) => p.path == '/auth/refresh',
      );
      expect(refresh.data, isNull);
      expect(marcadoWeb(refresh), isTrue);
      expect(await sessao.tokenRefresh(), isNull);
      expect(await sessao.tokenAcesso(), 'novo');

      // Os outros pedidos não levam credenciais nem o cabeçalho.
      await api.obter<List<dynamic>>('https://minio.exemplo/f.pdf');
      final outros = servidor.pedidos.where((p) => p.path != '/auth/refresh');
      expect(outros.where(marcadoWeb), isEmpty);
    });

    test('recarregar a página recupera a sessão pelo cookie', () async {
      final servidor = ServidorFalso({
        '/auth/refresh': (_) =>
            json(200, {'access_token': token('participante')}),
      });
      final (api, _, sessao) = montar(servidor, web: true);
      // Sem nada em memória (página recarregada).
      expect(await api.recuperarSessao(), token('participante'));
      expect(servidor.pedidos.single.path, '/auth/refresh');
      expect(servidor.pedidos.single.data, isNull);
      expect(await sessao.tokenRefresh(), isNull);
      // Com o acesso em memória não volta a pedir.
      await api.recuperarSessao();
      expect(servidor.pedidos, hasLength(1));
    });

    test('sem cookie, recuperar a sessão não avisa a app', () async {
      final servidor = ServidorFalso({
        '/auth/refresh': (_) => json(401, {'code': 'sessao_invalida'}),
      });
      final (api, _, _) = montar(servidor, web: true);
      var terminou = false;
      api.aoTerminarSessao = () => terminou = true;
      expect(await api.recuperarSessao(), isNull);
      expect(terminou, isFalse);
    });

    test('sair chama /auth/sair sem corpo e apaga o acesso', () async {
      final servidor = ServidorFalso({'/auth/sair': (_) => json(204, {})});
      final (_, auth, sessao) = montar(servidor, web: true);
      await sessao.guardar(acesso: 'a');
      await auth.sair();
      final sair = servidor.pedidos.single;
      expect(sair.path, '/auth/sair');
      expect(sair.data, isNull);
      expect(marcadoWeb(sair), isTrue);
      expect(await sessao.tokenAcesso(), isNull);
    });

    test('ArmazenamentoSessaoSeguro na web não escreve no browser', () async {
      FlutterSecureStorage.setMockInitialValues({});
      const armazenamento = FlutterSecureStorage();
      final sessao = ArmazenamentoSessaoSeguro(
        armazenamento: armazenamento,
        web: true,
      );
      await sessao.guardar(acesso: 'a', refresh: 'r');
      expect(await sessao.tokenAcesso(), 'a');
      expect(await sessao.tokenRefresh(), isNull);
      expect(await armazenamento.readAll(), isEmpty);
      await sessao.terminar();
      expect(await sessao.tokenAcesso(), isNull);
    });

    test('ArmazenamentoSessaoSeguro no telemóvel continua a guardar', () async {
      FlutterSecureStorage.setMockInitialValues({});
      const armazenamento = FlutterSecureStorage();
      final sessao = ArmazenamentoSessaoSeguro(armazenamento: armazenamento);
      await sessao.guardar(acesso: 'a', refresh: 'r');
      expect(await sessao.tokenRefresh(), 'r');
      expect(await sessao.tokenAcesso(), 'a');
      expect(await armazenamento.readAll(), hasLength(2));
    });
  });
}
