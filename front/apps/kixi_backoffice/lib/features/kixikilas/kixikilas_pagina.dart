import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'nova_kixikila_pagina.dart';

final filtroKixikilasProvider = NotifierProvider<_Filtro, String?>(_Filtro.new);

class _Filtro extends Notifier<String?> {
  @override
  String? build() {
    ref.reiniciarComASessao();
    return null;
  }

  void escolher(String? estado) => state = estado;
}

final kixikilasAdminProvider = FutureProvider.autoDispose<List<KixikilaAdmin>>((
  ref,
) {
  ref.exigirSessao();
  return ref
      .watch(mercadoProvider)
      .listarAdmin(estado: ref.watch(filtroKixikilasProvider));
});

/// Mockup O02 · Kixikilas (RF-MKT-01, 02, 06, RF-ORD-04). Publicar segue os quatro olhos:
/// o botão não aparece a quem criou o rascunho (a API também o recusa). Uma kixikila que
/// não encheu no prazo fica "por decidir": o operador adia ou cancela.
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
                  ('ordem_definida', 'Com ordem'),
                  ('ativa', 'Ativas'),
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

  Future<void> _adiar(
    BuildContext context,
    WidgetRef ref,
    KixikilaAdmin k,
  ) async {
    final datas = await showDialog<(DateTime, DateTime, String)>(
      context: context,
      builder: (_) => DialogoAdiar(kixikila: k),
    );
    if (datas == null || !context.mounted) return;
    final servico = ref.read(mercadoProvider);
    await _acao(
      context,
      ref,
      () => servico.adiar(
        k.id,
        dataInicio: datas.$1,
        candidaturasAte: datas.$2,
        motivo: datas.$3,
      ),
      '${k.referencia} adiada para ${formatarData(datas.$1)}.',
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
                  DataCell(
                    k.precisaDecisao
                        ? Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              KixiEstadoChip(k.estado),
                              const SizedBox(width: 6),
                              const Tooltip(
                                message:
                                    'O prazo das candidaturas passou sem '
                                    'encher: adiar ou cancelar (RF-ORD-04).',
                                child: Text(
                                  'Por decidir',
                                  style: TextStyle(
                                    color: KixiCores.aviso,
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                              ),
                            ],
                          )
                        : KixiEstadoChip(k.estado),
                  ),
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
                        if (k.temOrdem)
                          TextButton(
                            onPressed: () =>
                                context.go('/kixikilas/${k.id}/ordem'),
                            child: const Text('Ver ordem'),
                          ),
                        if (k.estado == 'publicada')
                          TextButton(
                            onPressed: () => _adiar(context, ref, k),
                            child: const Text('Adiar'),
                          ),
                        // Antes da ordem, ou com os mandatos fora do prazo.
                        if (k.cancelavel)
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

/// RF-ORD-04 · Adiar uma kixikila que não encheu (sem mockup). Mantém as candidaturas.
class DialogoAdiar extends StatefulWidget {
  const DialogoAdiar({super.key, required this.kixikila});

  final KixikilaAdmin kixikila;

  @override
  State<DialogoAdiar> createState() => _DialogoAdiarState();
}

class _DialogoAdiarState extends State<DialogoAdiar> {
  final _inicio = TextEditingController();
  final _prazo = TextEditingController();
  final _motivo = TextEditingController();

  @override
  void dispose() {
    _inicio.dispose();
    _prazo.dispose();
    _motivo.dispose();
    super.dispose();
  }

  (DateTime, DateTime, String)? get _datas {
    final inicio = lerData(_inicio.text);
    final prazo = lerData(_prazo.text);
    final motivo = _motivo.text.trim();
    if (inicio == null || prazo == null || motivo.length < 3) return null;
    if (!prazo.isBefore(inicio) ||
        !inicio.isAfter(widget.kixikila.dataInicio)) {
      return null;
    }
    return (inicio, prazo, motivo);
  }

  @override
  Widget build(BuildContext context) {
    final k = widget.kixikila;
    return AlertDialog(
      title: Text('Adiar ${k.referencia}'),
      content: SizedBox(
        width: 440,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              '${k.candidaturas} de ${k.participantes} vagas preenchidas. Início '
              'atual: ${formatarData(k.dataInicio)}. As candidaturas mantêm-se.',
            ),
            const SizedBox(height: 16),
            CampoData(
              rotulo: 'Nova data de início',
              controlador: _inicio,
              aoMudar: () => setState(() {}),
            ),
            const SizedBox(height: 12),
            CampoData(
              rotulo: 'Candidaturas até',
              controlador: _prazo,
              aoMudar: () => setState(() {}),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _motivo,
              maxLength: 500,
              onChanged: (_) => setState(() {}),
              decoration: const InputDecoration(labelText: 'Motivo'),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Voltar'),
        ),
        FilledButton(
          onPressed: _datas == null
              ? null
              : () => Navigator.of(context).pop(_datas),
          child: const Text('Adiar'),
        ),
      ],
    );
  }
}
