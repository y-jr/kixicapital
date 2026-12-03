import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// O dia do balancete (null = hoje, como na API).
final dataBalanceteProvider = NotifierProvider<DataBalancete, DateTime?>(
  DataBalancete.new,
);

class DataBalancete extends Notifier<DateTime?> {
  @override
  DateTime? build() {
    ref.reiniciarComASessao();
    return null;
  }

  void escolher(DateTime data) => state = DateUtils.dateOnly(data);
}

final balanceteProvider = FutureProvider.autoDispose<Balancete>((ref) {
  ref.exigirSessao();
  return ref
      .watch(liquidacaoProvider)
      .balancete(data: ref.watch(dataBalanceteProvider));
});

/// As verificações do RF-RAZ-05, pelos códigos da API.
const _verificacoes = {
  'soma_zero': 'A soma de todos os saldos é zero',
  'transacoes_equilibradas': 'Cada transação soma zero',
  'natureza_das_contas': 'Cada conta tem o saldo do lado certo',
  'kixikilas_concluidas_a_zero': 'Kixikilas concluídas sem saldo em liquidação',
  'flg_confere': 'FLG igual ao último extrato do banco de custódia',
};

/// Uma linha da tabela: as contas do mesmo tipo somadas (os donos são ids, que não se
/// mostram).
class _Grupo {
  _Grupo(this.tipo, this.rotulo, this.natureza);

  final String tipo;
  final String rotulo;
  final String natureza;
  int saldo = 0;
  int contas = 0;
  bool naturezaCerta = true;
}

/// Mockup O08 · Razão e balancete (RF-RAZ-04, RF-RAZ-05). Os saldos de todas as contas no
/// fim do dia, incluindo o IVA a pagar, o total (que tem de dar zero), as kixikilas em
/// liquidação e as verificações. Tudo calculado pela API.
// TODO(RF-BKO-05): "Exportar" do mockup.
class RazaoPagina extends ConsumerWidget {
  const RazaoPagina({super.key});

  Future<void> _escolherData(BuildContext context, WidgetRef ref) async {
    final hoje = DateTime.now();
    final escolhida = await showDatePicker(
      context: context,
      initialDate: ref.read(dataBalanceteProvider) ?? hoje,
      firstDate: DateTime(2026),
      lastDate: hoje,
      helpText: 'Saldos ao fim do dia',
    );
    if (escolhida != null) {
      ref.read(dataBalanceteProvider.notifier).escolher(escolhida);
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final data = ref.watch(dataBalanceteProvider) ?? DateTime.now();
    final balancete = ref.watch(balanceteProvider);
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
                  child: Text('Balancete', style: tema.textTheme.headlineSmall),
                ),
                const SizedBox(height: 4),
                Text(
                  'Livro-razão de dupla entrada · saldos ao fim do dia',
                  style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
                ),
              ],
            ),
            OutlinedButton.icon(
              onPressed: () => _escolherData(context, ref),
              icon: const Icon(Icons.calendar_today_outlined, size: 18),
              label: Text(formatarData(data)),
            ),
          ],
        ),
        const SizedBox(height: 20),
        balancete.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (b) => _Conteudo(balancete: b),
        ),
      ],
    );
  }
}

class _Conteudo extends StatelessWidget {
  const _Conteudo({required this.balancete});

  final Balancete balancete;

  @override
  Widget build(BuildContext context) {
    final b = balancete;
    final flg = b.contas
        .where((c) => c.tipo == 'flg_custodia')
        .fold(0, (s, c) => s + c.saldo);
    final emLiquidacao = b.kixikilasEmLiquidacao.fold(0, (s, k) => s + k.saldo);
    // O último extrato do banco de custódia até esta data contra o FLG (null: sem extrato).
    final flgConfere = b.verificacoes
        .where((v) => v.codigo == 'flg_confere')
        .firstOrNull
        ?.ok;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: 16,
          runSpacing: 16,
          children: [
            _Resumo(
              child: KixiCaixa(
                tipo: b.equilibrado ? KixiCaixaTipo.info : KixiCaixaTipo.erro,
                texto: b.equilibrado
                    ? 'Razão equilibrado: débitos = créditos = '
                          '${formatarKz(b.totalDevedor)}.'
                    : 'Razão desequilibrado: soma dos saldos '
                          '${formatarKz(b.total)}. Veja as verificações.',
              ),
            ),
            _Resumo(
              child: KixiCaixa(
                tipo: switch (flgConfere) {
                  true => KixiCaixaTipo.info,
                  false => KixiCaixaTipo.erro,
                  null => KixiCaixaTipo.aviso,
                },
                texto: switch (flgConfere) {
                  true =>
                    'FLG reconciliado: razão ${formatarKz(flg)} = extrato do banco '
                        'de custódia.',
                  false =>
                    'FLG não confere: o razão (${formatarKz(flg)}) é diferente do '
                        'extrato do banco de custódia. Não se aprovam saídas.',
                  null =>
                    'FLG no razão: ${formatarKz(flg)}. Sem extrato do banco de '
                        'custódia para comparar.',
                },
              ),
            ),
            _Resumo(
              child: KixiCaixa(
                tipo: emLiquidacao == 0
                    ? KixiCaixaTipo.info
                    : KixiCaixaTipo.aviso,
                texto:
                    'Kixikilas em liquidação: ${b.kixikilasEmLiquidacao.length}, '
                    'saldo ${formatarKz(emLiquidacao)}.',
              ),
            ),
          ],
        ),
        const SizedBox(height: 20),
        _Contas(balancete: b),
        const SizedBox(height: 20),
        Wrap(
          spacing: 20,
          runSpacing: 20,
          children: [
            ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 560),
              child: _Verificacoes(balancete: b),
            ),
            if (b.kixikilasEmLiquidacao.isNotEmpty)
              ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 560),
                child: _EmLiquidacao(kixikilas: b.kixikilasEmLiquidacao),
              ),
          ],
        ),
      ],
    );
  }
}

class _Resumo extends StatelessWidget {
  const _Resumo({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) => SizedBox(width: 340, child: child);
}

class _Contas extends StatelessWidget {
  const _Contas({required this.balancete});

  final Balancete balancete;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final grupos = <String, _Grupo>{};
    for (final c in balancete.contas) {
      final g = grupos.putIfAbsent(
        c.tipo,
        () => _Grupo(c.tipo, c.rotulo, c.natureza),
      );
      g
        ..saldo += c.saldo
        ..contas += 1
        ..naturezaCerta = g.naturezaCerta && c.naturezaCerta;
    }
    // A ordem do mockup: ativos, passivos, receitas.
    final ordem = contasDoRazao.keys.toList();
    final linhas = grupos.values.toList()
      ..sort((a, b) {
        int i(String t) => ordem.contains(t) ? ordem.indexOf(t) : ordem.length;
        return i(a.tipo).compareTo(i(b.tipo));
      });
    String kz(int v) => formatarKz(v).replaceAll(' Kz', '');
    final suave = TextStyle(color: esquema.onSurfaceVariant);
    const forte = TextStyle(fontWeight: FontWeight.w800);
    return Card(
      clipBehavior: Clip.antiAlias,
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: DataTable(
          columnSpacing: 32,
          horizontalMargin: 16,
          columns: const [
            DataColumn(label: Text('Conta')),
            DataColumn(label: Text('Natureza')),
            DataColumn(label: Text('Saldo devedor (Kz)'), numeric: true),
            DataColumn(label: Text('Saldo credor (Kz)'), numeric: true),
          ],
          rows: [
            for (final g in linhas)
              DataRow(
                cells: [
                  DataCell(
                    Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          g.contas > 1 ? '${g.rotulo} (${g.contas})' : g.rotulo,
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                        if (!g.naturezaCerta) ...[
                          const SizedBox(width: 6),
                          Tooltip(
                            message: 'Saldo do lado errado',
                            child: Icon(
                              Icons.error_outline,
                              size: 18,
                              color: esquema.error,
                              semanticLabel: 'Saldo do lado errado',
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                  DataCell(Text(g.natureza)),
                  DataCell(
                    g.saldo > 0 ? Text(kz(g.saldo)) : Text('—', style: suave),
                  ),
                  DataCell(
                    g.saldo < 0
                        ? Text(kz(-g.saldo))
                        : Text(g.saldo == 0 ? '0,00' : '—', style: suave),
                  ),
                ],
              ),
            DataRow(
              color: WidgetStatePropertyAll(esquema.surfaceContainer),
              cells: [
                const DataCell(Text('Total', style: forte)),
                DataCell(
                  Text(
                    'Soma dos saldos: ${formatarKz(balancete.total)}',
                    style: TextStyle(
                      fontWeight: FontWeight.w700,
                      color: balancete.total == 0 ? null : esquema.error,
                    ),
                  ),
                ),
                DataCell(Text(kz(balancete.totalDevedor), style: forte)),
                DataCell(Text(kz(balancete.totalCredor), style: forte)),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _Verificacoes extends StatelessWidget {
  const _Verificacoes({required this.balancete});

  final Balancete balancete;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final esquema = tema.colorScheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('Verificações', style: tema.textTheme.titleMedium),
            const SizedBox(height: 8),
            for (final v in balancete.verificacoes)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: Icon(
                  switch (v.ok) {
                    true => Icons.check_circle_outline,
                    false => Icons.error_outline,
                    null => Icons.schedule,
                  },
                  color: switch (v.ok) {
                    true => esquema.primary,
                    false => esquema.error,
                    null => KixiCores.aviso,
                  },
                  semanticLabel: switch (v.ok) {
                    true => 'Certo',
                    false => 'Falhou',
                    null => 'Por verificar',
                  },
                ),
                title: Text(_verificacoes[v.codigo] ?? v.codigo),
                subtitle: Text(
                  v.codigo == 'soma_zero'
                      ? formatarKz(balancete.total)
                      : v.codigo == 'flg_confere'
                      ? switch (v.ok) {
                          true => 'Confere com o último extrato.',
                          false =>
                            'Não confere com o último extrato. Não se aprovam '
                                'saídas até a diferença ser explicada.',
                          null => 'Sem extrato do banco de custódia.',
                        }
                      : v.detalhe,
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _EmLiquidacao extends StatelessWidget {
  const _EmLiquidacao({required this.kixikilas});

  final List<KixikilaEmLiquidacao> kixikilas;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('Kixikilas em liquidação', style: tema.textTheme.titleMedium),
            const SizedBox(height: 8),
            for (final k in kixikilas)
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(
                  k.referencia ?? 'Kixikila',
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
                subtitle: k.estado == null
                    ? null
                    : Align(
                        alignment: Alignment.centerLeft,
                        child: KixiEstadoChip(k.estado!),
                      ),
                trailing: Text(
                  formatarKz(k.saldo),
                  style: TextStyle(
                    fontWeight: FontWeight.w700,
                    // Só uma kixikila concluída tem de estar a zero.
                    color: k.saldo != 0 && k.estado == 'concluida'
                        ? tema.colorScheme.error
                        : null,
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}
