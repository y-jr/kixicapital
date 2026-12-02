import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_core/kixi_core.dart';

import 'autenticacao_test.dart' show json, ServidorFalso;

Map<String, dynamic> relatorioJson() => {
  'tipo': 'comissao-banco',
  'colunas': [
    {'chave': 'banco', 'titulo': 'Banco', 'tipo': 'texto'},
    {'chave': 'ciclos', 'titulo': 'Ciclos', 'tipo': 'inteiro'},
    {'chave': 'comissao', 'titulo': 'Comissão', 'tipo': 'centimos'},
    {'chave': 'dia', 'titulo': 'Dia', 'tipo': 'data'},
    {'chave': 'novo', 'titulo': 'Novo', 'tipo': 'percentagem'},
  ],
  'linhas': [
    {'banco': 'BAI', 'ciclos': 3, 'comissao': 180000, 'dia': '2026-11-25'},
  ],
  'gerado_em': '2026-11-30T10:20:00Z',
};

void main() {
  test('RF-BKO-05: lê o contrato do relatório; cêntimos ficam inteiros', () {
    final r = Relatorio.deJson(relatorioJson());
    expect(r.tipo, 'comissao-banco');
    expect(r.colunas.map((c) => c.tipo), [
      TipoColuna.texto,
      TipoColuna.inteiro,
      TipoColuna.centimos,
      TipoColuna.data,
      TipoColuna.texto, // tipo desconhecido mostra-se como texto
    ]);
    expect(r.linhas.single['comissao'], isA<int>());
    expect(r.geradoEm, DateTime.utc(2026, 11, 30, 10, 20));
    expect(
      TipoRelatorio.deCaminho('kixikilas-ativas'),
      TipoRelatorio.kixikilasAtivas,
    );
  });

  test('filtros vão na query como datas ISO; CSV com formato=csv', () async {
    final servidor = ServidorFalso({
      '/admin/relatorios/volume': (o) => o.queryParameters['formato'] == 'csv'
          ? ResponseBody.fromBytes(
              utf8.encode('mes;valor\n2026-11;150000000\n'),
              200,
              headers: {
                'content-type': ['text/csv; charset=utf-8'],
              },
            )
          : json(200, {...relatorioJson(), 'tipo': 'volume'}),
    });
    final sessao = ArmazenamentoSessaoEmMemoria();
    final api = ClienteApi(
      config: const KixiConfig(apiUrl: 'http://api.test'),
      sessao: sessao,
      dio: Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'))
        ..httpClientAdapter = servidor,
    );
    final servico = ServicoRelatorios(api);
    final filtro = FiltroRelatorio(
      de: DateTime(2026, 11),
      ate: DateTime(2026, 11, 30),
      bancoId: 'b-1',
    );

    await servico.obter(TipoRelatorio.volume, filtro);
    expect(servidor.pedidos.last.queryParameters, {
      'de': '2026-11-01',
      'ate': '2026-11-30',
      'banco': 'b-1',
    });

    final csv = await servico.csv(TipoRelatorio.volume, filtro);
    expect(servidor.pedidos.last.queryParameters['formato'], 'csv');
    expect(utf8.decode(csv), startsWith('mes;valor'));
    expect(
      ServicoRelatorios.nomeFicheiro(TipoRelatorio.volume, filtro),
      'kixi-volume_2026-11-01_2026-11-30.csv',
    );
    expect(
      const FiltroRelatorio().paraQuery(),
      isEmpty,
      reason: 'sem filtros, sem parâmetros',
    );
  });

  test(
    'erro num pedido de bytes chega como ProblemaApi com o detalhe',
    () async {
      final servidor = ServidorFalso({
        '/admin/relatorios/volume': (_) => json(422, {
          'code': 'intervalo_invalido',
          'title': 'Intervalo inválido',
          'detail': 'A data inicial é depois da final.',
        }),
      });
      final api = ClienteApi(
        config: const KixiConfig(apiUrl: 'http://api.test'),
        sessao: ArmazenamentoSessaoEmMemoria(),
        dio: Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'))
          ..httpClientAdapter = servidor,
      );
      await expectLater(
        ServicoRelatorios(api)
            .csv(TipoRelatorio.volume, const FiltroRelatorio()),
        throwsA(
          isA<ProblemaApi>().having(
            (p) => p.detalhe,
            'detalhe',
            'A data inicial é depois da final.',
          ),
        ),
      );
    },
  );
}
