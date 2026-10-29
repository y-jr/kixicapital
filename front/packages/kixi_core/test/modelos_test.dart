import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_core/kixi_core.dart';

void main() {
  test('KixikilaResumo lê o JSON da API e estima a cabeça líquida', () {
    final k = KixikilaResumo.deJson({
      'id': '0b7c',
      'referencia': 'K-1033',
      'banco_criador': 'BPC',
      'nivel': 'terciario',
      'contribuicao_mensal': 25000000,
      'participantes': 6,
      'vagas': 2,
      'duracao_meses': 6,
      'data_inicio': '2026-12-01',
      'data_fim': '2027-05-31',
      'compativel': true,
    });
    expect(k.nivel, NivelMercado.terciario);
    expect(k.cabeca, 150000000);
    expect(k.cabecaLiquidaEstimada, 148500000);
  });

  test('ProblemaApi lê problem+json', () {
    final p = ProblemaApi.deJson(422, {
      'status': 422,
      'code': 'excede_limite',
      'title': 'Regra de negócio',
      'detail': 'Compromisso acima de 30% do salário',
    });
    expect(p.codigo, 'excede_limite');
    expect(p.naoAutenticado, isFalse);
  });

  test('chave de idempotência tem 32 caracteres hexadecimais', () {
    expect(
      ClienteApi.novaChaveIdempotencia(),
      matches(RegExp(r'^[0-9a-f]{32}$')),
    );
  });
}
