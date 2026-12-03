import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// O relatório aberto (por omissão, o volume).
final tipoRelatorioProvider = NotifierProvider<TipoEscolhido, TipoRelatorio>(
  TipoEscolhido.new,
);

class TipoEscolhido extends Notifier<TipoRelatorio> {
  @override
  TipoRelatorio build() {
    ref.reiniciarComASessao();
    return TipoRelatorio.volume;
  }

  void escolher(TipoRelatorio tipo) => state = tipo;
}

/// Os filtros: por omissão, do dia 1 do mês até hoje, todos os bancos.
final filtroRelatorioProvider =
    NotifierProvider<FiltroRelatorioEscolhido, FiltroRelatorio>(
      FiltroRelatorioEscolhido.new,
    );

class FiltroRelatorioEscolhido extends Notifier<FiltroRelatorio> {
  @override
  FiltroRelatorio build() {
    ref.reiniciarComASessao();
    final hoje = DateUtils.dateOnly(DateTime.now());
    return FiltroRelatorio(de: DateTime(hoje.year, hoje.month), ate: hoje);
  }

  void de(DateTime? data) => state = state.copiar(de: () => data);

  void ate(DateTime? data) => state = state.copiar(ate: () => data);

  void banco(String? id) => state = state.copiar(bancoId: () => id);
}

final relatorioProvider = FutureProvider.autoDispose<Relatorio>((ref) {
  ref.exigirSessao();
  return ref
      .watch(relatoriosProvider)
      .obter(
        ref.watch(tipoRelatorioProvider),
        ref.watch(filtroRelatorioProvider),
      );
});

/// O valor de uma célula pelo tipo da coluna: cêntimos em Kz (1.500.000,00 Kz), datas
/// dd/mm/aaaa, inteiros com separador de milhares. Sem valor: "—".
String formatarCelula(ColunaRelatorio coluna, Object? valor) {
  if (valor == null) return '—';
  return switch (coluna.tipo) {
    TipoColuna.centimos when valor is int => formatarKz(valor),
    TipoColuna.inteiro when valor is int => formatarInteiro(valor),
    TipoColuna.data when valor is String => switch (DateTime.tryParse(valor)) {
      final data? => formatarData(data),
      null => valor,
    },
    _ => '$valor',
  };
}

/// RF-BKO-05 · Relatórios (sem mockup próprio; segue o O05 e o O08): volume, comissão por
/// banco, kixikilas ativas, participantes e exceções, por intervalo de datas e banco. Os
/// valores vêm calculados da API; o CSV é o da API, descarregado tal como vem.
class RelatoriosPagina extends ConsumerWidget {
  const RelatoriosPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final tipo = ref.watch(tipoRelatorioProvider);
    final relatorio = ref.watch(relatorioProvider);
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Wrap(
          spacing: 24,
          runSpacing: 12,
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  header: true,
                  child: Text(
                    'Relatórios',
                    style: tema.textTheme.headlineSmall,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  'Volume, comissões, kixikilas, participantes e exceções.',
                  style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
                ),
              ],
            ),
            const _BotaoCsv(),
          ],
        ),
        const SizedBox(height: 16),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final t in TipoRelatorio.values)
              ChoiceChip(
                label: Text(t.rotulo),
                selected: t == tipo,
                onSelected: (_) =>
                    ref.read(tipoRelatorioProvider.notifier).escolher(t),
              ),
          ],
        ),
        const SizedBox(height: 16),
        const _Filtros(),
        const SizedBox(height: 20),
        relatorio.when(
          skipLoadingOnReload: false,
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (r) => _Resultado(relatorio: r),
        ),
      ],
    );
  }
}

class _Filtros extends ConsumerWidget {
  const _Filtros();

  /// O "de" não passa do "até" e vice-versa.
  Future<void> _escolher(
    BuildContext context, {
    required DateTime? atual,
    required DateTime? minimo,
    required DateTime? maximo,
    required String ajuda,
    required void Function(DateTime) aoEscolher,
  }) async {
    final hoje = DateUtils.dateOnly(DateTime.now());
    final primeiro = minimo ?? DateTime(2026);
    final ultimo = maximo ?? hoje;
    var inicial = atual ?? ultimo;
    if (inicial.isBefore(primeiro)) inicial = primeiro;
    if (inicial.isAfter(ultimo)) inicial = ultimo;
    final escolhida = await showDatePicker(
      context: context,
      initialDate: inicial,
      firstDate: primeiro,
      lastDate: ultimo,
      helpText: ajuda,
    );
    if (escolhida != null) aoEscolher(DateUtils.dateOnly(escolhida));
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final filtro = ref.watch(filtroRelatorioProvider);
    final notifier = ref.read(filtroRelatorioProvider.notifier);
    final bancos = ref.watch(listaBancosProvider).value ?? const <Banco>[];
    return Wrap(
      spacing: 12,
      runSpacing: 12,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        OutlinedButton.icon(
          onPressed: () => _escolher(
            context,
            atual: filtro.de,
            minimo: null,
            maximo: filtro.ate,
            ajuda: 'Desde o dia',
            aoEscolher: notifier.de,
          ),
          icon: const Icon(Icons.calendar_today_outlined, size: 18),
          label: Text(
            filtro.de == null ? 'De: início' : 'De ${formatarData(filtro.de!)}',
          ),
        ),
        OutlinedButton.icon(
          onPressed: () => _escolher(
            context,
            atual: filtro.ate,
            minimo: filtro.de,
            maximo: null,
            ajuda: 'Até ao dia',
            aoEscolher: notifier.ate,
          ),
          icon: const Icon(Icons.event_outlined, size: 18),
          label: Text(
            filtro.ate == null
                ? 'Até: hoje'
                : 'Até ${formatarData(filtro.ate!)}',
          ),
        ),
        SizedBox(
          width: 300,
          child: DropdownButtonFormField<String?>(
            // Muda quando a lista de bancos chega.
            key: ValueKey(bancos.length),
            initialValue: filtro.bancoId,
            isDense: true,
            isExpanded: true,
            decoration: const InputDecoration(labelText: 'Banco'),
            items: [
              const DropdownMenuItem(child: Text('Todos os bancos')),
              for (final b in bancos)
                DropdownMenuItem(
                  value: b.id,
                  child: Text(b.nome, overflow: TextOverflow.ellipsis),
                ),
            ],
            onChanged: notifier.banco,
          ),
        ),
      ],
    );
  }
}

/// "Descarregar CSV": o mesmo relatório e os mesmos filtros, com `?formato=csv`.
class _BotaoCsv extends ConsumerStatefulWidget {
  const _BotaoCsv();

  @override
  ConsumerState<_BotaoCsv> createState() => _BotaoCsvState();
}

class _BotaoCsvState extends ConsumerState<_BotaoCsv> {
  bool _aDescarregar = false;

  Future<void> _descarregar() async {
    final tipo = ref.read(tipoRelatorioProvider);
    final filtro = ref.read(filtroRelatorioProvider);
    final guardar = ref.read(guardarFicheiroProvider);
    final mensagens = ScaffoldMessenger.of(context);
    setState(() => _aDescarregar = true);
    try {
      final bytes = await ref.read(relatoriosProvider).csv(tipo, filtro);
      await guardar(ServicoRelatorios.nomeFicheiro(tipo, filtro), bytes);
    } on Object catch (e) {
      mensagens.showSnackBar(SnackBar(content: Text(textoErro(e))));
    } finally {
      if (mounted) setState(() => _aDescarregar = false);
    }
  }

  @override
  Widget build(BuildContext context) => FilledButton.icon(
    onPressed: _aDescarregar ? null : _descarregar,
    icon: _aDescarregar
        ? const SizedBox.square(
            dimension: 18,
            child: CircularProgressIndicator(strokeWidth: 2),
          )
        : const Icon(Icons.download_outlined, size: 18),
    label: const Text('Descarregar CSV'),
  );
}

class _Resultado extends StatelessWidget {
  const _Resultado({required this.relatorio});

  final Relatorio relatorio;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final r = relatorio;
    final local = r.geradoEm.toLocal();
    final hora =
        '${local.hour.toString().padLeft(2, '0')}:'
        '${local.minute.toString().padLeft(2, '0')}';
    final numericas = {TipoColuna.centimos, TipoColuna.inteiro};
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          '${r.linhas.length == 1 ? '1 linha' : '${r.linhas.length} linhas'} · '
          'gerado em ${formatarData(local)} às $hora',
          style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
        ),
        const SizedBox(height: 8),
        if (r.linhas.isEmpty)
          const Card(
            child: Padding(
              padding: EdgeInsets.all(32),
              child: Center(child: Text('Sem dados neste período.')),
            ),
          )
        else
          Card(
            clipBehavior: Clip.antiAlias,
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: DataTable(
                columnSpacing: 32,
                horizontalMargin: 16,
                columns: [
                  for (final c in r.colunas)
                    DataColumn(
                      label: Text(c.titulo),
                      numeric: numericas.contains(c.tipo),
                    ),
                ],
                rows: [
                  for (final linha in r.linhas)
                    DataRow(
                      cells: [
                        for (final c in r.colunas)
                          DataCell(Text(formatarCelula(c, linha[c.chave]))),
                      ],
                    ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}
