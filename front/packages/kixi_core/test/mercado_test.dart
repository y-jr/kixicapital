import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_core/kixi_core.dart';

import 'autenticacao_test.dart' show json, ServidorFalso;

Map<String, dynamic> _kixikila(String id) => {
  'id': id,
  'referencia': 'K-1045',
  'banco_criador': 'BPC',
  'nivel': 'terciario',
  'contribuicao_mensal': 10000000,
  'participantes': 6,
  'vagas': 2,
  'duracao_meses': 6,
  'data_inicio': '2026-12-01',
  'data_fim': '2027-05-01',
  'candidaturas_ate': '2026-11-20',
  'recebes': 59400000,
  'compativel': true,
  'capacidade_disponivel': 10500000,
};

void main() {
  test('mercado paginado: filtros e cursor vão para o servidor', () async {
    final servidor = ServidorFalso({
      '/kixikilas': (o) => o.queryParameters['cursor'] == null
          ? json(200, {
              'itens': [_kixikila('k-1')],
              'proximo_cursor': 'c-2',
            })
          : json(200, {
              'itens': [_kixikila('k-2')],
              'proximo_cursor': null,
            }),
    });
    final dio = Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'))
      ..httpClientAdapter = servidor;
    final mercado = ServicoMercado(
      ClienteApi(
        config: const KixiConfig(apiUrl: 'http://api.test'),
        sessao: ArmazenamentoSessaoEmMemoria(),
        dio: dio,
      ),
    );
    const filtro = FiltroMercado(
      nivel: NivelMercado.primario,
      bancoId: 'b-1',
      soCompativeis: false,
    );

    final primeira = await mercado.mercado(filtro: filtro);
    expect(primeira.itens.single.id, 'k-1');
    expect(primeira.proximoCursor, 'c-2');
    expect(servidor.pedidos.last.queryParameters, {
      'nivel': 'primario',
      'banco': 'b-1',
      'compativeis': false,
      'limite': 30,
    });

    final segunda = await mercado.mercado(filtro: filtro, cursor: 'c-2');
    expect(segunda.itens.single.id, 'k-2');
    expect(segunda.proximoCursor, isNull);
    expect(servidor.pedidos.last.queryParameters['cursor'], 'c-2');

    await mercado.mercado();
    expect(servidor.pedidos.last.queryParameters, {
      'compativeis': true,
      'limite': 30,
    });
  });

  test('o filtro serve de chave: igual com os mesmos valores', () {
    const a = FiltroMercado(nivel: NivelMercado.secundario);
    expect(a, const FiltroMercado(nivel: NivelMercado.secundario));
    expect(a.copiar(nivel: () => null), const FiltroMercado());
    expect(a.copiar(soCompativeis: false).soCompativeis, isFalse);
    expect(a.copiar(soCompativeis: false).nivel, NivelMercado.secundario);
  });
}
