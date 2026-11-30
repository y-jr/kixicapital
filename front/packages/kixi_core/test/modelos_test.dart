import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_core/kixi_core.dart';

void main() {
  test('KixikilaMercado lê o JSON da API; o valor a receber vem da API', () {
    final k = KixikilaMercado.deJson({
      'id': '0b7c',
      'referencia': 'K-1033',
      'banco_criador': 'BPC',
      'nivel': 'terciario',
      'contribuicao_mensal': 25000000,
      'participantes': 6,
      'vagas': 2,
      'duracao_meses': 6,
      'data_inicio': '2026-12-01',
      'data_fim': '2027-05-01',
      'candidaturas_ate': '2026-11-20',
      'recebes': 148500000,
      'compativel': true,
      'capacidade_disponivel': 25500000,
    });
    expect(k.nivel, NivelMercado.terciario);
    expect(k.nivel.mercado, 'Mercado terciário');
    expect(k.cabeca, 150000000);
    expect(k.comissao, 1500000);
  });

  test('erro de capacidade traz os valores (ecrã 17)', () {
    final p = ProblemaApi.deJson(422, {
      'code': 'fora_da_capacidade',
      'compromisso_atual': 15000000,
      'total': 55000000,
      'limite': 42500000,
    });
    expect(p.inteiro('total'), 55000000);
    expect(p.inteiro('inexistente'), isNull);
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
