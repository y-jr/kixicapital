import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import '../mercado/mercado_pagina.dart';

final minhasParticipacoesProvider =
    FutureProvider.autoDispose<List<Candidatura>>((ref) {
      ref.exigirSessao();
      return ref.watch(mercadoProvider).minhasParticipacoes();
    });

final _historicoProvider = NotifierProvider<_Separador, bool>(_Separador.new);

class _Separador extends Notifier<bool> {
  @override
  bool build() {
    ref.reiniciarComASessao();
    return false;
  }

  void escolher(bool historico) => state = historico;
}

/// Mockup 12 · Ordens (RF-CAN-06, RF-CAN-07). O próximo pagamento e os pagamentos feitos
/// são da carteira (RF-CAR-03, S5).
class OrdensPagina extends ConsumerWidget {
  const OrdensPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final historico = ref.watch(_historicoProvider);
    final lista = ref.watch(minhasParticipacoesProvider);
    return RefreshIndicator(
      onRefresh: () => ref.refresh(minhasParticipacoesProvider.future),
      child: ListView(
        padding: const EdgeInsets.fromLTRB(20, 20, 20, 32),
        children: [
          Semantics(
            header: true,
            child: Text('Ordens', style: tema.textTheme.headlineSmall),
          ),
          const SizedBox(height: 14),
          lista.when(
            loading: () => const Padding(
              padding: EdgeInsets.all(32),
              child: Center(child: CircularProgressIndicator()),
            ),
            error: (e, _) =>
                KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
            data: (todas) {
              final emCurso = [
                for (final c in todas)
                  if (c.emCurso) c,
              ];
              final passadas = [
                for (final c in todas)
                  if (!c.emCurso) c,
              ];
              final mostradas = historico ? passadas : emCurso;
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  SegmentedButton<bool>(
                    showSelectedIcon: false,
                    segments: [
                      ButtonSegment(
                        value: false,
                        label: Text('Em curso · ${emCurso.length}'),
                      ),
                      ButtonSegment(
                        value: true,
                        label: Text('Histórico · ${passadas.length}'),
                      ),
                    ],
                    selected: {historico},
                    onSelectionChanged: (s) =>
                        ref.read(_historicoProvider.notifier).escolher(s.first),
                  ),
                  const SizedBox(height: 14),
                  if (mostradas.isEmpty)
                    Padding(
                      padding: const EdgeInsets.all(28),
                      child: Column(
                        children: [
                          Text(
                            historico
                                ? 'Ainda não tens histórico.'
                                : 'Ainda não estás em nenhuma kixikila.',
                            textAlign: TextAlign.center,
                          ),
                          if (!historico) ...[
                            const SizedBox(height: 12),
                            OutlinedButton(
                              onPressed: () => context.go('/mercado'),
                              child: const Text('Ver o mercado'),
                            ),
                          ],
                        ],
                      ),
                    ),
                  for (final c in mostradas) ...[
                    _Cartao(c: c),
                    const SizedBox(height: 12),
                  ],
                ],
              );
            },
          ),
        ],
      ),
    );
  }
}

class _Cartao extends ConsumerWidget {
  const _Cartao({required this.c});

  final Candidatura c;

  Future<void> _desistir(BuildContext context, WidgetRef ref) async {
    final confirmou = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Desistir da candidatura?'),
        content: Text(
          'Libertamos a vaga na ${c.referencia} e '
          '${formatarKz(c.contribuicaoMensal)} da tua capacidade.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Voltar'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Desistir'),
          ),
        ],
      ),
    );
    if (confirmou != true) return;
    try {
      await ref.read(mercadoProvider).desistir(c.id);
      ref
        ..invalidate(minhasParticipacoesProvider)
        ..invalidate(capacidadeProvider)
        ..invalidate(mercadoListaProvider);
    } on Object catch (e) {
      if (context.mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(textoErro(e))));
      }
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final destaque = c.estado == 'ativa' || c.podeAssinar;
    return Card(
      shape: RoundedRectangleBorder(
        borderRadius: const BorderRadius.all(Radius.circular(16)),
        side: destaque
            ? const BorderSide(color: KixiCores.verde500, width: 2)
            : BorderSide.none,
      ),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'Referência',
                        style: TextStyle(
                          fontSize: 12,
                          color: tema.colorScheme.onSurfaceVariant,
                        ),
                      ),
                      Text(
                        '${c.referencia} · ${c.bancoCriador}',
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                    ],
                  ),
                ),
                KixiEstadoChip(c.estado),
              ],
            ),
            const SizedBox(height: 8),
            _Linha('Contribuição', '${formatarKz(c.contribuicaoMensal)}/mês'),
            if (c.estado == 'em_analise')
              _Linha('Resposta do ${c.banco} até', formatarData(c.analiseAte)),
            if (c.posicao != null) ...[
              _Linha('Posição', '${c.posicao} de ${c.participantes}'),
              if (c.recebeEm != null)
                _Linha('Recebes a', formatarData(c.recebeEm!)),
            ],
            if (c.estado == 'aprovada' && c.posicao == null)
              const Padding(
                padding: EdgeInsets.only(top: 8),
                child: KixiCaixa(
                  texto:
                      'O teu banco aprovou. O sorteio da ordem é feito quando '
                      'todas as vagas estiverem aprovadas.',
                ),
              ),
            if (c.podeAssinar)
              const Padding(
                padding: EdgeInsets.only(top: 8),
                child: KixiCaixa(
                  texto:
                      'A ordem foi sorteada. Assina o mandato de débito para a '
                      'kixikila arrancar.',
                ),
              ),
            if (c.estado == 'rejeitada' && c.motivo != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                  'Motivo: ${c.motivo}',
                  style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
                ),
              ),
            if (c.podeAssinar) ...[
              const SizedBox(height: 12),
              FilledButton(
                onPressed: () => context.go('/participacao/${c.id}/mandato'),
                child: const Text('Assinar mandato'),
              ),
            ],
            if (c.podeDesistir) ...[
              const SizedBox(height: 12),
              OutlinedButton(
                style: OutlinedButton.styleFrom(
                  foregroundColor: tema.colorScheme.error,
                ),
                onPressed: () => _desistir(context, ref),
                child: const Text('Desistir da candidatura'),
              ),
            ],
            if (c.posicao != null && c.emCurso)
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton.icon(
                  onPressed: () =>
                      context.go('/participacao/${c.id}/calendario'),
                  icon: const Icon(Icons.chevron_right),
                  iconAlignment: IconAlignment.end,
                  label: const Text('Ver calendário'),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _Linha extends StatelessWidget {
  const _Linha(this.rotulo, this.valor);

  final String rotulo;
  final String valor;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 4),
    child: Row(
      children: [
        Expanded(
          child: Text(
            rotulo,
            style: TextStyle(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
        ),
        Text(valor, style: const TextStyle(fontWeight: FontWeight.w700)),
      ],
    ),
  );
}
