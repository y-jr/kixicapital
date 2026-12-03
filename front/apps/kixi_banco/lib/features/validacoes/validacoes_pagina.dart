import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Filtro escolhido na fila (B03). Por omissão, as pendentes.
final filtroValidacoesProvider = NotifierProvider<_Filtro, EstadoValidacao?>(
  _Filtro.new,
);

class _Filtro extends Notifier<EstadoValidacao?> {
  @override
  EstadoValidacao? build() {
    ref.reiniciarComASessao();
    return EstadoValidacao.pendente;
  }

  void escolher(EstadoValidacao? estado) => state = estado;
}

final filaValidacoesProvider =
    FutureProvider.autoDispose<List<ValidacaoNaFila>>((ref) {
      ref.exigirSessao();
      return ref
          .watch(validacaoProvider)
          .fila(estado: ref.watch(filtroValidacoesProvider));
    });

/// Mockup B03 · Validações de clientes (RF-BKO-01). BI e conta mascarados; os dados
/// completos só no detalhe (B04), que fica na auditoria.
class ValidacoesPagina extends ConsumerWidget {
  const ValidacoesPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final filtro = ref.watch(filtroValidacoesProvider);
    final fila = ref.watch(filaValidacoesProvider);
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Wrap(
          spacing: 24,
          runSpacing: 16,
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.end,
          children: [
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  header: true,
                  child: Text(
                    'Validações de clientes',
                    style: tema.textTheme.headlineSmall,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  'Confirme a titularidade da conta e o salário mensal líquido.',
                  style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
                ),
              ],
            ),
            Wrap(
              spacing: 8,
              children: [
                for (final (estado, rotulo) in const [
                  (EstadoValidacao.pendente, 'Pendentes'),
                  (EstadoValidacao.aprovada, 'Aprovadas'),
                  (EstadoValidacao.rejeitada, 'Rejeitadas'),
                  (EstadoValidacao.expirada, 'Expiradas'),
                ])
                  ChoiceChip(
                    label: Text(
                      estado == filtro && fila.hasValue
                          ? '$rotulo · ${fila.value!.length}'
                          : rotulo,
                    ),
                    selected: estado == filtro,
                    onSelected: (_) => ref
                        .read(filtroValidacoesProvider.notifier)
                        .escolher(estado),
                  ),
              ],
            ),
          ],
        ),
        const SizedBox(height: 20),
        fila.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (lista) => lista.isEmpty
              ? const Padding(
                  padding: EdgeInsets.all(32),
                  child: Center(child: Text('Sem validações neste estado.')),
                )
              : _Tabela(lista: lista),
        ),
        const SizedBox(height: 20),
        const KixiCaixa(
          texto:
              'A Kixi não pede salário ao cliente: o valor validado pelo banco é a '
              'única fonte para calcular a capacidade.',
        ),
      ],
    );
  }
}

class _Tabela extends StatelessWidget {
  const _Tabela({required this.lista});

  final List<ValidacaoNaFila> lista;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final hoje = DateUtils.dateOnly(DateTime.now());
    const mono = TextStyle(fontFeatures: [FontFeature.tabularFigures()]);
    return Card(
      clipBehavior: Clip.antiAlias,
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: DataTable(
          showCheckboxColumn: false,
          columns: const [
            DataColumn(label: Text('Cliente')),
            DataColumn(label: Text('BI')),
            DataColumn(label: Text('Conta')),
            DataColumn(label: Text('Salário')),
            DataColumn(label: Text('Pedido')),
            DataColumn(label: Text('Prazo')),
            DataColumn(label: Text('Estado')),
          ],
          rows: [
            for (final v in lista)
              DataRow(
                onSelectChanged: (_) => context.go('/validacoes/${v.id}'),
                cells: [
                  DataCell(
                    Row(
                      children: [
                        CircleAvatar(
                          radius: 16,
                          backgroundColor: esquema.tertiaryContainer,
                          child: Text(
                            _iniciais(v.cliente),
                            style: TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.w800,
                              color: esquema.onTertiaryContainer,
                            ),
                          ),
                        ),
                        const SizedBox(width: 10),
                        Text(
                          v.cliente,
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                      ],
                    ),
                  ),
                  DataCell(Text(v.biMascarado, style: mono)),
                  DataCell(Text(v.contaMascarada, style: mono)),
                  DataCell(
                    Text(
                      v.salarioValidado == null
                          ? 'Por validar'
                          : formatarKz(v.salarioValidado!),
                      style: TextStyle(
                        color: v.salarioValidado == null
                            ? esquema.onSurfaceVariant
                            : null,
                      ),
                    ),
                  ),
                  DataCell(Text(formatarDiaHora(v.pedidoEm))),
                  DataCell(
                    _Prazo(
                      prazo: v.prazoDecisao,
                      hoje: hoje,
                      pendente: v.estado == EstadoValidacao.pendente,
                    ),
                  ),
                  DataCell(KixiEstadoChip(v.estado.name)),
                ],
              ),
          ],
        ),
      ),
    );
  }

  static String _iniciais(String nome) => nome
      .split(RegExp(r'\s+'))
      .where((p) => p.isNotEmpty)
      .map((p) => p[0])
      .take(2)
      .join()
      .toUpperCase();
}

/// Prazo a vermelho quando é hoje ou já passou (mockup B03, "Hoje 17:00").
class _Prazo extends StatelessWidget {
  const _Prazo({
    required this.prazo,
    required this.hoje,
    required this.pendente,
  });

  final DateTime prazo;
  final DateTime hoje;
  final bool pendente;

  @override
  Widget build(BuildContext context) {
    final urgente = pendente && !prazo.isAfter(hoje);
    final texto = !pendente
        ? '—'
        : prazo == hoje
        ? 'Hoje'
        : prazo.isBefore(hoje)
        ? 'Passou (${formatarData(prazo)})'
        : formatarData(prazo);
    return Text(
      texto,
      style: TextStyle(
        color: urgente ? Theme.of(context).colorScheme.error : null,
        fontWeight: urgente ? FontWeight.w700 : null,
      ),
    );
  }
}
