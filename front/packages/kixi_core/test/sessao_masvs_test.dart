import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_core/kixi_core.dart';

import 'autenticacao_test.dart' show json, token, ServidorFalso;

class MarcaEmMemoria implements MarcaInstalacao {
  bool marcada = false;

  @override
  Future<bool> existe() async => marcada;

  @override
  Future<void> marcar() async => marcada = true;
}

class SessaoQueFalha extends ArmazenamentoSessaoEmMemoria {
  @override
  Future<void> terminar() => Future.error(StateError('Keychain indisponível'));
}

/// Um provider com dados do utilizador, como os das apps.
final _dadosProvider = FutureProvider.autoDispose<String>((ref) async {
  final id = ref.exigirSessao();
  final carteira = await ref
      .watch(clienteApiProvider)
      .obter<Map<String, dynamic>>('/me/carteira');
  return '$id:${carteira['saldo']}';
});

/// Estado de um ecrã (filtro), como os das apps.
final _filtroProvider = NotifierProvider<_Filtro, String>(_Filtro.new);

class _Filtro extends Notifier<String> {
  @override
  String build() {
    ref.reiniciarComASessao();
    return 'todos';
  }

  void escolher(String valor) => state = valor;
}

void main() {
  group('primeiro arranque depois de reinstalar (iOS, Keychain)', () {
    test('apaga os tokens que sobreviveram à desinstalação e marca', () async {
      final marca = MarcaEmMemoria();
      final sessao = ArmazenamentoSessaoEmMemoria();
      await sessao.guardar(acesso: 'a', refresh: 'r');

      expect(
        await limparSessaoDeOutraInstalacao(marca: marca, sessao: sessao),
        isTrue,
      );
      expect(await sessao.tokenRefresh(), isNull);
      expect(await sessao.tokenAcesso(), isNull);
      expect(marca.marcada, isTrue);
    });

    test('nos arranques seguintes não toca na sessão', () async {
      final marca = MarcaEmMemoria()..marcada = true;
      final sessao = ArmazenamentoSessaoEmMemoria();
      await sessao.guardar(acesso: 'a', refresh: 'r');

      expect(
        await limparSessaoDeOutraInstalacao(marca: marca, sessao: sessao),
        isFalse,
      );
      expect(await sessao.tokenRefresh(), 'r');
    });

    test('se apagar falhar, não marca: tenta no próximo arranque', () async {
      final marca = MarcaEmMemoria();
      await expectLater(
        limparSessaoDeOutraInstalacao(marca: marca, sessao: SessaoQueFalha()),
        throwsStateError,
      );
      expect(marca.marcada, isFalse);
    });
  });

  group('ao terminar a sessão, os dados do utilizador saem da memória', () {
    late ServidorFalso servidor;
    late ArmazenamentoSessaoEmMemoria sessao;
    late ProviderContainer container;

    setUp(() async {
      servidor = ServidorFalso({
        '/me/carteira': (_) => json(200, {'saldo': 150}),
        '/auth/sair': (_) => json(204, {}),
      });
      sessao = ArmazenamentoSessaoEmMemoria();
      await sessao.guardar(acesso: token('participante'), refresh: 'r-1');
      final dio = Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'))
        ..httpClientAdapter = servidor;
      container = ProviderContainer.test(
        retry: novaTentativa,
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
      );
      await container.read(utilizadorAtualProvider.future);
    });

    test(
      'sair: o provider falha sem pedir e sai da memória com o ecrã',
      () async {
        final escuta = container.listen(_dadosProvider, (_, _) {});
        expect(await container.read(_dadosProvider.future), 'u-1:150');
        final pedidos = servidor.pedidos.length;

        await container.read(utilizadorAtualProvider.notifier).sair();
        await container.pump();

        await expectLater(
          container.read(_dadosProvider.future),
          throwsA(same(semSessao)),
        );
        // Só o POST /auth/sair: sem sessão, a carteira não se pede.
        expect(servidor.pedidos.skip(pedidos).map((p) => p.path), [
          '/auth/sair',
        ]);
        // O ecrã sai (o router leva à entrada): o provider deixa de existir.
        escuta.close();
        await container.pump();
        expect(container.exists(_dadosProvider), isFalse);
      },
    );

    test('sessão expirada (refresh recusado) também invalida', () async {
      container.listen(_dadosProvider, (_, _) {});
      await container.read(_dadosProvider.future);
      container.read(utilizadorAtualProvider.notifier).terminada();
      await expectLater(
        container.read(_dadosProvider.future),
        throwsA(same(semSessao)),
      );
    });

    test(
      'os filtros voltam ao valor inicial para o próximo utilizador',
      () async {
        container.listen(_filtroProvider, (_, _) {});
        container.read(_filtroProvider.notifier).escolher('taxas');
        expect(container.read(_filtroProvider), 'taxas');

        container.read(utilizadorAtualProvider.notifier).terminada();
        await container.pump();
        expect(container.read(_filtroProvider), 'todos');
      },
    );

    test('o cache de um ecrã também se apaga ao sair', () async {
      final emCache = FutureProvider.autoDispose<String>((ref) async {
        ref
          ..exigirSessao()
          ..manterEmCache(const Duration(minutes: 1));
        final c = await ref
            .watch(clienteApiProvider)
            .obter<Map<String, dynamic>>('/me/carteira');
        return '${c['saldo']}';
      });
      final escuta = container.listen(emCache, (_, _) {});
      expect(await container.read(emCache.future), '150');
      escuta.close();
      await container.pump();
      // Ainda em cache: ler outra vez não faz pedido.
      final pedidos = servidor.pedidos.length;
      expect(await container.read(emCache.future), '150');
      expect(servidor.pedidos.length, pedidos);

      // Ao sair, o cache sai logo da memória, sem esperar que alguém o leia.
      container.read(utilizadorAtualProvider.notifier).terminada();
      await container.pump();
      expect(container.exists(emCache), isFalse);
    });
  });

  group('novas tentativas dos providers (RNF-16)', () {
    test('não repete erros que vão falhar sempre', () {
      for (final status in [400, 401, 403, 404, 409, 422, 429, 500]) {
        expect(
          novaTentativa(
            0,
            ProblemaApi(status: status, codigo: 'x', titulo: 'x'),
          ),
          isNull,
          reason: '$status',
        );
      }
      expect(novaTentativa(0, StateError('x')), isNull);
    });

    test('sem ligação ou 503: duas vezes, 2 s e 4 s', () {
      expect(
        novaTentativa(0, ProblemaApi.semLigacao),
        const Duration(seconds: 2),
      );
      expect(
        novaTentativa(
          1,
          const ProblemaApi(status: 503, codigo: 'x', titulo: 'x'),
        ),
        const Duration(seconds: 4),
      );
      expect(novaTentativa(2, ProblemaApi.semLigacao), isNull);
    });
  });

  group('web: sessão pelo cookie HttpOnly', () {
    ProviderContainer montarWeb(ServidorFalso servidor) {
      final sessao = ArmazenamentoSessaoEmMemoria();
      const config = KixiConfig(
        apiUrl: 'http://api.test',
        refreshEmCookie: true,
      );
      final dio = Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'))
        ..httpClientAdapter = servidor;
      return ProviderContainer.test(
        overrides: [
          configProvider.overrideWithValue(config),
          sessaoProvider.overrideWithValue(sessao),
          clienteApiProvider.overrideWithValue(
            ClienteApi(config: config, sessao: sessao, dio: dio),
          ),
        ],
      );
    }

    test('ao recarregar a página, a sessão volta pelo cookie', () async {
      final servidor = ServidorFalso({
        '/auth/refresh': (_) =>
            json(200, {'access_token': token('participante')}),
        '/auth/sair': (_) => json(204, {}),
      });
      final container = montarWeb(servidor);
      final u = await container.read(utilizadorAtualProvider.future);
      expect(u?.papel, Papel.participante);
      expect(servidor.pedidos.single.path, '/auth/refresh');

      // Depois de sair, não há sessão para recuperar (o servidor apagou o cookie).
      await container.read(utilizadorAtualProvider.notifier).sair();
      expect(servidor.pedidos.last.path, '/auth/sair');
      expect(container.read(utilizadorAtualProvider).value, isNull);
    });

    test('sem cookie, abre sem sessão', () async {
      final servidor = ServidorFalso({
        '/auth/refresh': (_) => json(401, {'code': 'sessao_invalida'}),
      });
      final container = montarWeb(servidor);
      expect(await container.read(utilizadorAtualProvider.future), isNull);
    });
  });
}
