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

  test('S4: KixikilaAdmin e Mandato com dia_salario; simulação com IVA', () {
    final s = SimulacaoCiclo.deJson({
      'cabeca': 60000000,
      'comissao': 600000,
      'parte_kixi': 420000,
      'parte_bancos': 180000,
      'liquido_beneficiario': 59400000,
      'iva': 51579,
      'receita_kixi': 368421,
    });
    expect(s.receitaKixi + s.iva, s.parteKixi);
    final c = Capacidade.deJson({
      'salario_validado': 85000000,
      'compromisso_global': 0,
      'capacidade_por_nivel': {'terciario': 25500000},
      'disponivel_por_nivel': {'terciario': 25500000},
      'niveis_comprometidos': ['primario'],
    });
    expect(c.niveisComprometidos, {NivelMercado.primario});
  });

  test('S4: lote, balancete e contribuição do banco', () {
    final l = LoteResumo.deJson({
      'id': '3f2a9c1b-0000-4000-8000-000000000031',
      'banco_id': 'b-1',
      'banco': 'BAI',
      'tipo': 'comissoes',
      'estado': 'gerado',
      'data_valor': '2026-10-29',
      'total': 6480000,
      'registos': 4,
      'gerado_por': 'job:comissoes',
      'gerado_por_operador_id': null,
      'gerado_em': '2026-10-28T23:40:00Z',
      'por_aprovar': true,
      'pode_aprovar': true,
    });
    expect(l.codigo, 'L-3F2A9C1B');
    expect(l.rotuloTipo, 'Comissões aos bancos');
    expect(l.autor, 'kixi-worker');
    final b = Balancete.deJson({
      'data': '2026-10-28',
      'contas': [
        {
          'codigo': 'flg_custodia',
          'tipo': 'flg_custodia',
          'dono': null,
          'saldo': 1000,
          'natureza_certa': true,
        },
        {
          'codigo': 'iva_a_pagar',
          'tipo': 'iva_a_pagar',
          'dono': null,
          'saldo': -1000,
          'natureza_certa': true,
        },
      ],
      'total': 0,
      'kixikilas_em_liquidacao': <Object>[],
      'verificacoes': <Object>[],
      'equilibrado': true,
    });
    expect(b.totalDevedor, b.totalCredor);
    expect(b.contas.last.rotulo, 'IVA a pagar');
    final contribuicao = ContribuicaoCliente.deJson({
      'participacao_id': 'p-1',
      'contribuicao_id': 'co-1',
      'cliente': 'Ana',
      'referencia': 'C1',
      'valor': 100,
      'estado': 'falha',
      'retorno': null,
      'excecoes': [
        {'id': 'e', 'tipo': 'incumprimento_reportado', 'estado': 'aberta'},
      ],
    });
    expect(contribuicao.podeReportar, isFalse);
  });

  test('S5: carteira, preferências e receitas do painel', () {
    final c = Carteira.deJson({
      'comprometido_mes': 15000000,
      'reservado_em_analise': 10000000,
      'salario_validado': 85000000,
      'capacidade_disponivel': 500000,
      'disponivel_por_nivel': {'terciario': 500000},
      'total_contribuido': 95000000,
      'total_recebido': 49500000,
      'proximo_debito': null,
      'proximo_recebimento': null,
    });
    expect(c.disponivelPorNivel[NivelMercado.terciario], 500000);
    final p = PreferenciasNotificacao.deJson({
      'sms_debitos_recebimentos': true,
      'novas_kixikilas': false,
      'obrigatorias': ['debito'],
      'sms_desligavel': ['debito', 'recebimento'],
    });
    expect(p.copiar(novasKixikilas: true).paraJson(), {
      'sms_debitos_recebimentos': true,
      'novas_kixikilas': true,
    });
    final r = ReceitasDoMes.deJson({
      'mes': '2026-10',
      'comissoes_liquidas': 100,
      'iva_comissoes': 14,
      'taxas_liquidas': 50,
      'iva_taxas': 7,
    });
    expect(r.mes, DateTime(2026, 10));
    expect(r.totalLiquido, 150);
    expect(r.totalIva, 21);
  });

  test('taxa_anual_em_atraso tem texto próprio', () {
    expect(
      textoErro(
        const ProblemaApi(
          status: 403,
          codigo: 'taxa_anual_em_atraso',
          titulo: 'x',
        ),
      ),
      startsWith('Tens a taxa anual por pagar'),
    );
  });
}
