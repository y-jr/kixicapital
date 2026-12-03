import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import '../../router.dart' show podeAbrir;

final painelAdminProvider = FutureProvider.autoDispose<PainelAdmin>((ref) {
  ref.exigirSessao();
  return ref.watch(liquidacaoProvider).painel();
});

/// Mockup O01 · Painel de operações (RF-BKO-04, RF-BKO-05): lotes por aprovar, exceções
/// por resolver, estado do balancete, cabeças pagas no mês e nos últimos 6 meses, e as
/// receitas da Kixi sem IVA (o IVA à parte), contra o mês anterior. Tudo vem do razão,
/// pela API.
// TODO(RF-BKO-05): as kixikilas ativas, os participantes validados e a parte dos bancos
// do mockup (a API ainda não as dá).
class PainelPagina extends ConsumerWidget {
  const PainelPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final painel = ref.watch(painelAdminProvider);
    final papel = ref.watch(utilizadorAtualProvider).value?.papel;
    // Os atalhos só para as páginas do papel (o menu é filtrado por papel).
    VoidCallback? ir(String caminho) =>
        podeAbrir(papel, caminho) ? () => context.go(caminho) : null;
    final mes = formatarMesAno(DateTime.now()).split(' ').first.toLowerCase();
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Semantics(
          header: true,
          child: Text(
            'Painel de operações',
            style: tema.textTheme.headlineSmall,
          ),
        ),
        const SizedBox(height: 4),
        Text(
          'Dados de ${formatarData(DateTime.now())}',
          style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
        ),
        const SizedBox(height: 20),
        painel.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (p) {
            final b = p.balancete;
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Wrap(
                  spacing: 16,
                  runSpacing: 16,
                  children: [
                    _Kpi(
                      icone: Icons.inventory_2_outlined,
                      valor: '${p.lotesPorAprovar}',
                      rotulo: 'Lotes por aprovar',
                      nota: formatarKz(p.valorPorAprovar),
                      aoTocar: ir('/lotes'),
                    ),
                    _Kpi(
                      icone: Icons.report_problem_outlined,
                      valor: '${p.excecoesPorResolver}',
                      rotulo: 'Exceções por resolver',
                      alerta: p.excecoesPorResolver > 0,
                      aoTocar: ir('/excecoes'),
                    ),
                    _CabecasPagas(
                      valor: p.valorPagoMes,
                      cabecas: p.cabecasPagasMes,
                      mes: mes,
                    ),
                    _Kpi(
                      icone: b.equilibrado
                          ? Icons.check_circle_outline
                          : Icons.error_outline,
                      valor: b.equilibrado ? 'Equilibrado' : 'Desequilibrado',
                      // A hora do último job de verificação, não a do pedido.
                      rotulo:
                          'Balancete · última verificação '
                          '${formatarDiaHora(b.verificadoEm)}',
                      positivo: b.equilibrado && b.flgConfere != false,
                      alerta: !b.equilibrado || b.flgConfere == false,
                      nota: [
                        if (!b.equilibrado)
                          '${b.transacoesDesequilibradas} transações · '
                              '${b.contasComNaturezaErrada} contas',
                        switch (b.flgConfere) {
                          true => 'FLG = extrato do banco de custódia',
                          false => 'FLG não confere com o extrato',
                          null => 'Sem extrato do banco de custódia',
                        },
                      ].join('\n'),
                      aoTocar: ir('/razao'),
                    ),
                  ],
                ),
                const SizedBox(height: 20),
                Wrap(
                  spacing: 20,
                  runSpacing: 20,
                  children: [
                    ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 640),
                      child: _Cabecas(painel: p),
                    ),
                    ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 460),
                      child: _RequerAtencao(painel: p, ir: ir),
                    ),
                  ],
                ),
              ],
            );
          },
        ),
      ],
    );
  }
}

class _Kpi extends StatelessWidget {
  const _Kpi({
    required this.icone,
    required this.valor,
    required this.rotulo,
    this.nota,
    this.positivo = false,
    this.alerta = false,
    this.aoTocar,
  });

  final IconData icone;
  final String valor;
  final String rotulo;
  final String? nota;
  final bool positivo;
  final bool alerta;
  final VoidCallback? aoTocar;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final esquema = tema.colorScheme;
    return SizedBox(
      width: 260,
      child: Card(
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: aoTocar,
          child: Padding(
            padding: const EdgeInsets.all(18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(icone, color: alerta ? esquema.error : esquema.primary),
                const SizedBox(height: 10),
                Text(
                  valor,
                  style: tema.textTheme.headlineSmall?.copyWith(
                    color: positivo
                        ? esquema.primary
                        : alerta
                        ? esquema.error
                        : null,
                  ),
                ),
                Text(rotulo, style: TextStyle(color: esquema.onSurfaceVariant)),
                if (nota != null) ...[
                  const SizedBox(height: 4),
                  Text(
                    nota!,
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// O cartão em destaque do mockup: "Cabeças pagas em outubro · Kz".
class _CabecasPagas extends StatelessWidget {
  const _CabecasPagas({
    required this.valor,
    required this.cabecas,
    required this.mes,
  });

  final int valor;
  final int cabecas;
  final String mes;

  @override
  Widget build(BuildContext context) => SizedBox(
    width: 300,
    child: ClipRRect(
      borderRadius: const BorderRadius.all(Radius.circular(16)),
      child: KixiFundoMarca(
        child: Padding(
          padding: const EdgeInsets.all(18),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Icon(Icons.account_balance_wallet_outlined),
              const SizedBox(height: 10),
              Text(
                formatarKz(valor),
                style: const TextStyle(
                  fontSize: 24,
                  fontWeight: FontWeight.w800,
                ),
              ),
              Text('Cabeças pagas em $mes'),
              const SizedBox(height: 4),
              Text(
                '$cabecas ${cabecas == 1 ? 'cabeça' : 'cabeças'}',
                style: const TextStyle(
                  fontWeight: FontWeight.w700,
                  color: KixiCores.menta400,
                ),
              ),
            ],
          ),
        ),
      ),
    ),
  );
}

class _RequerAtencao extends StatelessWidget {
  const _RequerAtencao({required this.painel, required this.ir});

  final PainelAdmin painel;
  final VoidCallback? Function(String caminho) ir;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final p = painel;
    final tipos = p.excecoesPorTipo.entries.where((e) => e.value > 0).toList()
      ..sort((a, b) => b.value.compareTo(a.value));
    final total = p.lotesPorAprovar + p.excecoesPorResolver;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    'Requer atenção',
                    style: tema.textTheme.titleMedium,
                  ),
                ),
                if (total > 0)
                  Badge(
                    label: Text('$total'),
                    backgroundColor: tema.colorScheme.error,
                    textColor: tema.colorScheme.onError,
                  ),
              ],
            ),
            const SizedBox(height: 8),
            if (total == 0)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 12),
                child: Text('Nada por aprovar nem por resolver.'),
              ),
            if (p.lotesPorAprovar > 0)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const CircleAvatar(
                  backgroundColor: KixiCores.avisoClaro,
                  child: Icon(
                    Icons.inventory_2_outlined,
                    size: 18,
                    color: KixiCores.aviso,
                  ),
                ),
                title: Text(
                  '${p.lotesPorAprovar} '
                  '${p.lotesPorAprovar == 1 ? 'lote por aprovar' : 'lotes por aprovar'}',
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                subtitle: Text('${formatarKz(p.valorPorAprovar)} no total'),
                trailing: const Icon(Icons.chevron_right),
                onTap: ir('/lotes'),
              ),
            for (final e in tipos)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: CircleAvatar(
                  backgroundColor: tema.colorScheme.errorContainer,
                  child: Icon(
                    Icons.report_problem_outlined,
                    size: 18,
                    color: tema.colorScheme.onErrorContainer,
                  ),
                ),
                title: Text(
                  rotuloTipoExcecao(e.key),
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                subtitle: Text(
                  '${e.value} ${e.value == 1 ? 'exceção por resolver' : 'exceções por resolver'}',
                ),
                trailing: const Icon(Icons.chevron_right),
                onTap: ir('/excecoes'),
              ),
          ],
        ),
      ),
    );
  }
}

const _mesesCurtos = [
  'Jan',
  'Fev',
  'Mar',
  'Abr',
  'Mai',
  'Jun',
  'Jul',
  'Ago',
  'Set',
  'Out',
  'Nov',
  'Dez',
];

/// Cêntimos em milhões de Kz com uma casa ("21,6"), arredondado meio para cima, sem double.
String milhoesDeKz(int centimos) {
  const milhao = 100000000; // 1.000.000,00 Kz em cêntimos
  final decimas = (centimos * 10 + milhao ~/ 2) ~/ milhao;
  return '${decimas ~/ 10},${decimas % 10}';
}

/// "Cabeças pagas por mês" (O01) e as receitas da Kixi, sem IVA, contra o mês anterior.
class _Cabecas extends StatelessWidget {
  const _Cabecas({required this.painel});

  final PainelAdmin painel;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final r = painel.receitas;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    'Cabeças pagas por mês',
                    style: tema.textTheme.titleMedium,
                  ),
                ),
                Text(
                  'milhões de Kz',
                  style: TextStyle(
                    fontSize: 12.5,
                    color: tema.colorScheme.onSurfaceVariant,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            if (painel.cabecasPorMes.isEmpty)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 24),
                child: Text('Ainda não há cabeças pagas.'),
              )
            else
              KixiGraficoBarras(
                barras: [
                  for (final c in painel.cabecasPorMes)
                    KixiBarra(
                      rotulo: _mesesCurtos[c.mes.month - 1],
                      valor: c.valorPago,
                      texto: milhoesDeKz(c.valorPago),
                    ),
                ],
              ),
            if (r != null) ...[
              const Divider(height: 28),
              _Receitas(receitas: r),
            ],
          ],
        ),
      ),
    );
  }
}

/// Receita Kixi do mês (comissões e taxas anuais), sem o IVA; o IVA aparece à parte.
class _Receitas extends StatelessWidget {
  const _Receitas({required this.receitas});

  final Receitas receitas;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final atual = receitas.mesAtual;
    final anterior = receitas.mesAnterior;
    final mes = formatarMesAno(atual.mes).split(' ').first.toLowerCase();
    Widget coluna(String rotulo, int valor, int valorAnterior) => SizedBox(
      width: 180,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(rotulo.toUpperCase(), style: tema.textTheme.labelSmall),
          Text(
            formatarKz(valor),
            style: const TextStyle(fontWeight: FontWeight.w800),
          ),
          Text(
            'vs. mês anterior: ${formatarKz(valorAnterior)}',
            style: TextStyle(
              fontSize: 12,
              color: tema.colorScheme.onSurfaceVariant,
            ),
          ),
        ],
      ),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          'Receitas de $mes (sem IVA)',
          style: tema.textTheme.titleSmall?.copyWith(
            fontWeight: FontWeight.w700,
          ),
        ),
        const SizedBox(height: 10),
        Wrap(
          spacing: 16,
          runSpacing: 12,
          children: [
            coluna(
              'Comissões',
              atual.comissoesLiquidas,
              anterior.comissoesLiquidas,
            ),
            coluna('Taxas anuais', atual.taxasLiquidas, anterior.taxasLiquidas),
            coluna('Total', atual.totalLiquido, anterior.totalLiquido),
          ],
        ),
        const SizedBox(height: 10),
        Text(
          'IVA à parte (a entregar ao Estado): comissões '
          '${formatarKz(atual.ivaComissoes)} · taxas anuais '
          '${formatarKz(atual.ivaTaxas)} · total ${formatarKz(atual.totalIva)}.',
          style: TextStyle(
            fontSize: 12.5,
            color: tema.colorScheme.onSurfaceVariant,
          ),
        ),
      ],
    );
  }
}
