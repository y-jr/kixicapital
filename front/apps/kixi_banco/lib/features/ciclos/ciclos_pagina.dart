import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

final ciclosProvider = FutureProvider.autoDispose<CiclosDoBanco>((ref) {
  ref.exigirSessao();
  return ref.watch(ciclosBancoProvider).ciclos();
});

/// "dd/mm" das tabelas dos mockups.
String diaMes(DateTime d) => formatarData(d).substring(0, 5);

/// Ciclos ainda sem retorno: as creditadas mostram-se como "—" (B07).
bool cicloSemRetorno(String estado) =>
    const {'agendado', 'em_cobranca'}.contains(estado);

/// Mockup B07 · Ciclos e obrigações (RF-BKO-02). Só os ciclos das kixikilas com clientes
/// do banco, com os valores desses clientes (TC-17). Uma linha por ciclo de cada kixikila
/// (o mockup agrupa por mês).
// TODO(RF-BKO-05): "Exportar CSV" do mockup.
class CiclosPagina extends ConsumerWidget {
  const CiclosPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final ciclos = ref.watch(ciclosProvider);
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Semantics(
          header: true,
          child: Text('Ciclos', style: tema.textTheme.headlineSmall),
        ),
        const SizedBox(height: 4),
        Text(
          'Contribuições que o banco transfere para o FLG em cada ciclo mensal.',
          style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
        ),
        const SizedBox(height: 20),
        ciclos.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (c) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              _Kpis(kpis: c.kpis),
              const SizedBox(height: 20),
              if (c.ciclos.isEmpty)
                const Padding(
                  padding: EdgeInsets.all(32),
                  child: Center(
                    child: Text('Ainda não há ciclos com clientes do banco.'),
                  ),
                )
              else
                _Tabela(ciclos: c.ciclos),
            ],
          ),
        ),
      ],
    );
  }
}

class _Kpis extends StatelessWidget {
  const _Kpis({required this.kpis});

  final KpisCiclos kpis;

  @override
  Widget build(BuildContext context) {
    final mes = formatarMesAno(DateTime.now()).split(' ').first.toLowerCase();
    final falhas = kpis.falhasUltimosCiclos;
    return Wrap(
      spacing: 16,
      runSpacing: 16,
      children: [
        _Kpi(
          icone: Icons.outbox_outlined,
          valor: kpis.proximoD5 == null ? '—' : formatarData(kpis.proximoD5!),
          rotulo: 'Próximo D−5 · lote de cobrança',
        ),
        _Kpi(
          icone: Icons.event_outlined,
          valor: kpis.proximoD0 == null ? '—' : formatarData(kpis.proximoD0!),
          rotulo: 'Próximo D0 · pagamento',
        ),
        _Kpi(
          icone: Icons.payments_outlined,
          valor: formatarKz(kpis.comissaoMes),
          rotulo: 'Comissão do banco · $mes',
          positivo: true,
        ),
        _Kpi(
          icone: Icons.warning_amber_outlined,
          valor: '$falhas',
          rotulo:
              '${falhas == 1 ? 'Falha' : 'Falhas'} nos últimos '
              '${kpis.ciclosConsiderados} ciclos',
          aviso: falhas > 0,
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
    this.positivo = false,
    this.aviso = false,
  });

  final IconData icone;
  final String valor;
  final String rotulo;
  final bool positivo;
  final bool aviso;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    return SizedBox(
      width: 240,
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(18),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(
                icone,
                color: aviso ? KixiCores.aviso : tema.colorScheme.primary,
              ),
              const SizedBox(height: 10),
              Text(
                valor,
                style: tema.textTheme.titleLarge?.copyWith(
                  color: positivo ? tema.colorScheme.primary : null,
                ),
              ),
              Text(
                rotulo,
                style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _Tabela extends StatelessWidget {
  const _Tabela({required this.ciclos});

  final List<LinhaCicloBanco> ciclos;

  @override
  Widget build(BuildContext context) {
    final suave = TextStyle(
      fontSize: 12.5,
      color: Theme.of(context).colorScheme.onSurfaceVariant,
    );
    return Card(
      clipBehavior: Clip.antiAlias,
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: DataTable(
          showCheckboxColumn: false,
          columnSpacing: 24,
          horizontalMargin: 16,
          dataRowMinHeight: 60,
          dataRowMaxHeight: 68,
          columns: const [
            DataColumn(label: Text('Ciclo')),
            DataColumn(label: Text('D−5')),
            DataColumn(label: Text('D0')),
            DataColumn(label: Text('Débitos'), numeric: true),
            DataColumn(label: Text('Total (Kz)'), numeric: true),
            DataColumn(label: Text('Creditadas'), numeric: true),
            DataColumn(label: Text('Estado')),
            DataColumn(label: Text('')),
          ],
          rows: [
            for (final c in ciclos)
              DataRow(
                onSelectChanged: (_) => context.go('/ciclos/${c.cicloId}'),
                cells: [
                  DataCell(
                    Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '${c.referencia} · ciclo ${c.numero}',
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                        Text(formatarMesAno(c.dataLiquidacao), style: suave),
                      ],
                    ),
                  ),
                  DataCell(Text(diaMes(c.dataInstrucao))),
                  DataCell(Text(diaMes(c.dataLiquidacao))),
                  DataCell(Text('${c.clientes}')),
                  DataCell(
                    Text(
                      formatarKz(c.valor).replaceAll(' Kz', ''),
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                  DataCell(
                    Text(
                      cicloSemRetorno(c.estado)
                          ? '—'
                          : '${c.creditadas}/${c.clientes}',
                    ),
                  ),
                  DataCell(
                    Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        KixiEstadoChip(c.estado),
                        if (c.excecoesAbertas > 0) ...[
                          const SizedBox(width: 6),
                          Tooltip(
                            message: 'Exceções por resolver',
                            child: Text(
                              '${c.excecoesAbertas} '
                              '${c.excecoesAbertas == 1 ? 'exceção' : 'exceções'}',
                              style: const TextStyle(
                                fontWeight: FontWeight.w700,
                                color: KixiCores.aviso,
                              ),
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                  DataCell(
                    IconButton(
                      tooltip: 'Abrir ${c.referencia} · ciclo ${c.numero}',
                      icon: const Icon(Icons.chevron_right),
                      onPressed: () => context.go('/ciclos/${c.cicloId}'),
                    ),
                  ),
                ],
              ),
          ],
        ),
      ),
    );
  }
}
