import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

final filtroKixikilasProvider = NotifierProvider<_Filtro, String?>(_Filtro.new);

class _Filtro extends Notifier<String?> {
  @override
  String? build() => null;

  void escolher(String? estado) => state = estado;
}

final kixikilasAdminProvider = FutureProvider.autoDispose<List<KixikilaAdmin>>(
  (ref) => ref
      .watch(mercadoProvider)
      .listarAdmin(estado: ref.watch(filtroKixikilasProvider)),
);

/// Mockup O02 · Kixikilas (RF-MKT-01, 02, 06). Publicar segue os quatro olhos: o
/// botão não aparece a quem criou o rascunho (a API também o recusa).
class KixikilasPagina extends ConsumerWidget {
  const KixikilasPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final lista = ref.watch(kixikilasAdminProvider);
    final filtro = ref.watch(filtroKixikilasProvider);
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Wrap(
          spacing: 16,
          runSpacing: 12,
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  header: true,
                  child: Text('Kixikilas', style: tema.textTheme.headlineSmall),
                ),
                if (lista.hasValue)
                  Text(
                    '${lista.value!.length} nesta lista',
                    style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
                  ),
              ],
            ),
            Wrap(
              spacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                for (final (estado, rotulo) in const [
                  (null, 'Todas'),
                  ('rascunho', 'Rascunhos'),
                  ('publicada', 'Publicadas'),
                  ('cancelada', 'Canceladas'),
                ])
                  ChoiceChip(
                    label: Text(rotulo),
                    selected: filtro == estado,
                    onSelected: (_) => ref
                        .read(filtroKixikilasProvider.notifier)
                        .escolher(estado),
                  ),
                const SizedBox(width: 8),
                FilledButton.icon(
                  onPressed: () => context.go('/kixikilas/nova'),
                  icon: const Icon(Icons.add),
                  label: const Text('Nova kixikila'),
                ),
              ],
            ),
          ],
        ),
        const SizedBox(height: 20),
        lista.when(
          loading: () => const Center(
            child: Padding(
              padding: EdgeInsets.all(32),
              child: CircularProgressIndicator(),
            ),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (kixikilas) => kixikilas.isEmpty
              ? const Padding(
                  padding: EdgeInsets.all(32),
                  child: Center(child: Text('Sem kixikilas neste estado.')),
                )
              : _Tabela(kixikilas: kixikilas),
        ),
      ],
    );
  }
}

class _Tabela extends ConsumerWidget {
  const _Tabela({required this.kixikilas});

  final List<KixikilaAdmin> kixikilas;

  Future<void> _acao(
    BuildContext context,
    WidgetRef ref,
    Future<Object?> Function() pedido,
    String feito,
  ) async {
    final mensagens = ScaffoldMessenger.of(context);
    try {
      await pedido();
      ref.invalidate(kixikilasAdminProvider);
      mensagens.showSnackBar(SnackBar(content: Text(feito)));
    } on Object catch (e) {
      mensagens.showSnackBar(SnackBar(content: Text(textoErro(e))));
    }
  }

  Future<void> _cancelar(
    BuildContext context,
    WidgetRef ref,
    KixikilaAdmin k,
  ) async {
    final motivo = await showDialog<String>(
      context: context,
      builder: (_) => const _DialogoCancelamento(),
    );
    if (motivo == null || !context.mounted) return;
    final servico = ref.read(mercadoProvider);
    await _acao(
      context,
      ref,
      () => servico.cancelar(k.id, motivo),
      '${k.referencia} cancelada. As candidaturas foram libertadas.',
    );
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final eu = ref.watch(utilizadorAtualProvider).value?.id;
    final servico = ref.read(mercadoProvider);
    return Card(
      clipBehavior: Clip.antiAlias,
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: DataTable(
          columns: const [
            DataColumn(label: Text('Ref.')),
            DataColumn(label: Text('Banco criador')),
            DataColumn(label: Text('Nível')),
            DataColumn(label: Text('Contribuição'), numeric: true),
            DataColumn(label: Text('Candidaturas')),
            DataColumn(label: Text('Início')),
            DataColumn(label: Text('Estado')),
            DataColumn(label: Text('Ações')),
          ],
          rows: [
            for (final k in kixikilas)
              DataRow(
                cells: [
                  DataCell(
                    Text(
                      k.referencia,
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                  DataCell(Text(k.bancoCriador)),
                  DataCell(Text(k.nivel.rotulo)),
                  DataCell(Text(formatarKz(k.contribuicaoMensal))),
                  DataCell(Text('${k.candidaturas} / ${k.participantes}')),
                  DataCell(Text(formatarData(k.dataInicio))),
                  DataCell(KixiEstadoChip(k.estado)),
                  DataCell(
                    Row(
                      children: [
                        if (k.estado == 'rascunho')
                          Tooltip(
                            message: k.criadaPor == eu
                                ? 'Quatro olhos: outro operador tem de publicar.'
                                : 'Publicar no mercado',
                            child: TextButton(
                              onPressed: k.criadaPor == eu
                                  ? null
                                  : () => _acao(
                                      context,
                                      ref,
                                      () => servico.publicar(k.id),
                                      '${k.referencia} publicada.',
                                    ),
                              child: const Text('Publicar'),
                            ),
                          ),
                        if (const [
                          'rascunho',
                          'publicada',
                          'completa',
                        ].contains(k.estado))
                          TextButton(
                            onPressed: () => _cancelar(context, ref, k),
                            child: const Text('Cancelar'),
                          ),
                      ],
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

class _DialogoCancelamento extends StatefulWidget {
  const _DialogoCancelamento();

  @override
  State<_DialogoCancelamento> createState() => _DialogoCancelamentoState();
}

class _DialogoCancelamentoState extends State<_DialogoCancelamento> {
  final _motivo = TextEditingController();

  @override
  void dispose() {
    _motivo.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Cancelar kixikila'),
    content: SizedBox(
      width: 420,
      child: TextField(
        controller: _motivo,
        autofocus: true,
        maxLength: 500,
        onChanged: (_) => setState(() {}),
        decoration: const InputDecoration(
          labelText: 'Motivo',
          helperText:
              'As candidaturas e as reservas de capacidade são libertadas.',
          helperMaxLines: 2,
        ),
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.of(context).pop(),
        child: const Text('Voltar'),
      ),
      FilledButton(
        style: FilledButton.styleFrom(
          backgroundColor: Theme.of(context).colorScheme.error,
        ),
        onPressed: _motivo.text.trim().length < 3
            ? null
            : () => Navigator.of(context).pop(_motivo.text.trim()),
        child: const Text('Cancelar kixikila'),
      ),
    ],
  );
}
