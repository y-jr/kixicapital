import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Filtros do O05: por omissão, os lotes por aprovar.
final filtroLotesProvider =
    NotifierProvider<FiltroLotes, (EstadoLote?, TipoLote?)>(FiltroLotes.new);

class FiltroLotes extends Notifier<(EstadoLote?, TipoLote?)> {
  @override
  (EstadoLote?, TipoLote?) build() {
    ref.reiniciarComASessao();
    return (EstadoLote.gerado, null);
  }

  void estado(EstadoLote? estado) => state = (estado, state.$2);

  void tipo(TipoLote? tipo) => state = (state.$1, tipo);
}

final lotesProvider = FutureProvider.autoDispose<List<LoteResumo>>((ref) {
  ref.exigirSessao();
  final (estado, tipo) = ref.watch(filtroLotesProvider);
  return ref.watch(liquidacaoProvider).lotes(estado: estado, tipo: tipo);
});

const _filtrosEstado = [
  (EstadoLote.gerado, 'Por aprovar'),
  (EstadoLote.aprovado, 'Aprovados'),
  (EstadoLote.enviado, 'Enviados'),
  (EstadoLote.envioIncerto, 'Envio incerto'),
  (EstadoLote.concluido, 'Concluídos'),
  (EstadoLote.recusado, 'Recusados'),
  (EstadoLote.rejeitado, 'Rejeitados'),
  (null, 'Todos'),
];

/// Mockup O05 · Lotes (RF-LIQ-04, RF-BKO-04). Nenhum lote sai sem aprovação; o detalhe e a
/// aprovação com TOTP estão no O06 (`/lotes/:id`).
class LotesPagina extends ConsumerWidget {
  const LotesPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final (estado, tipo) = ref.watch(filtroLotesProvider);
    final filtro = ref.read(filtroLotesProvider.notifier);
    final lotes = ref.watch(lotesProvider);
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Semantics(
          header: true,
          child: Text('Lotes', style: tema.textTheme.headlineSmall),
        ),
        const SizedBox(height: 4),
        Text(
          'Instruções enviadas aos bancos pelo gateway (SFTP · PGP).',
          style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
        ),
        const SizedBox(height: 16),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            for (final (valor, rotulo) in _filtrosEstado)
              ChoiceChip(
                label: Text(
                  valor == estado && lotes.hasValue
                      ? '$rotulo · ${lotes.value!.length}'
                      : rotulo,
                ),
                selected: valor == estado,
                onSelected: (_) => filtro.estado(valor),
              ),
            const SizedBox(width: 8),
            SizedBox(
              width: 280,
              child: DropdownButtonFormField<TipoLote?>(
                initialValue: tipo,
                isDense: true,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Tipo'),
                items: [
                  const DropdownMenuItem(child: Text('Todos os tipos')),
                  for (final t in TipoLote.values)
                    DropdownMenuItem(value: t, child: Text(t.rotulo)),
                ],
                onChanged: filtro.tipo,
              ),
            ),
          ],
        ),
        const SizedBox(height: 20),
        lotes.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (lista) => lista.isEmpty
              ? const Padding(
                  padding: EdgeInsets.all(32),
                  child: Center(child: Text('Sem lotes com estes filtros.')),
                )
              : _Tabela(lotes: lista),
        ),
        const SizedBox(height: 20),
        const KixiCaixa(
          texto:
              'Nenhum lote sai sem aprovação do Financeiro. Reenviar um lote ou '
              'reimportar um retorno não duplica movimentos.',
        ),
      ],
    );
  }
}

class _Tabela extends StatelessWidget {
  const _Tabela({required this.lotes});

  final List<LoteResumo> lotes;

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
            DataColumn(label: Text('Lote')),
            DataColumn(label: Text('Banco')),
            DataColumn(label: Text('Tipo')),
            DataColumn(label: Text('Registos'), numeric: true),
            DataColumn(label: Text('Total (Kz)'), numeric: true),
            DataColumn(label: Text('Gerado')),
            DataColumn(label: Text('Estado')),
            DataColumn(label: Text('')),
          ],
          rows: [
            for (final l in lotes)
              DataRow(
                onSelectChanged: (_) => context.go('/lotes/${l.id}'),
                cells: [
                  DataCell(
                    Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          l.codigo,
                          style: const TextStyle(
                            fontWeight: FontWeight.w700,
                            fontFeatures: [FontFeature.tabularFigures()],
                          ),
                        ),
                        Text(
                          'Data-valor ${formatarData(l.dataValor)}',
                          style: suave,
                        ),
                      ],
                    ),
                  ),
                  DataCell(Text(l.banco)),
                  DataCell(Text(l.rotuloTipo)),
                  DataCell(Text('${l.registos}')),
                  DataCell(
                    Text(
                      formatarKz(l.total).replaceAll(' Kz', ''),
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                  DataCell(Text('${l.autor} · ${formatarDiaHora(l.geradoEm)}')),
                  DataCell(KixiEstadoChip(l.estado)),
                  DataCell(
                    l.porAprovar
                        ? FilledButton(
                            style: FilledButton.styleFrom(
                              visualDensity: VisualDensity.compact,
                              minimumSize: const Size(64, 40),
                            ),
                            onPressed: () => context.go('/lotes/${l.id}'),
                            child: const Text('Rever'),
                          )
                        : IconButton(
                            tooltip: 'Abrir ${l.codigo}',
                            icon: const Icon(Icons.chevron_right),
                            onPressed: () => context.go('/lotes/${l.id}'),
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
