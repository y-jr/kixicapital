import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'escolher_meses.dart';
import 'mercado_pagina.dart';

final kixikilaProvider = FutureProvider.autoDispose
    .family<KixikilaMercado, String>((ref, id) {
      ref.exigirSessao();
      return ref.watch(mercadoProvider).detalhe(id);
    });

/// Mockup 08 · Detalhe da kixikila (RF-MKT-03). Sem juros: recebes o que o grupo contribui,
/// menos a comissão (regra 9: poupança coletiva, não investimento).
class KixikilaPagina extends ConsumerWidget {
  const KixikilaPagina({super.key, required this.id});

  final String id;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final kixikila = ref.watch(kixikilaProvider(id));
    return Scaffold(
      backgroundColor: Theme.of(context).colorScheme.surface,
      body: kixikila.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              children: [
                Align(
                  alignment: Alignment.centerLeft,
                  child: IconButton(
                    tooltip: 'Voltar',
                    icon: const Icon(Icons.arrow_back),
                    onPressed: () => context.go('/mercado'),
                  ),
                ),
                KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
              ],
            ),
          ),
        ),
        data: (k) => _Detalhe(k: k),
      ),
    );
  }
}

class _Detalhe extends ConsumerWidget {
  const _Detalhe({required this.k});

  final KixikilaMercado k;

  Future<void> _desistir(BuildContext context, WidgetRef ref) async {
    try {
      await ref.read(mercadoProvider).desistir(k.minhaCandidatura!);
      ref
        ..invalidate(kixikilaProvider(k.id))
        ..invalidate(mercadoListaProvider)
        ..invalidate(capacidadeProvider);
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Desististe da candidatura. A capacidade foi libertada.',
            ),
          ),
        );
      }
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
    final capacidade = ref.watch(capacidadeProvider).value;
    return Column(
      children: [
        Expanded(
          child: ListView(
            padding: EdgeInsets.zero,
            children: [
              KixiFundoMarca(
                child: SafeArea(
                  bottom: false,
                  child: Padding(
                    padding: const EdgeInsets.fromLTRB(8, 4, 20, 22),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            IconButton(
                              tooltip: 'Voltar',
                              color: Colors.white,
                              icon: const Icon(Icons.arrow_back),
                              onPressed: () => context.canPop()
                                  ? context.pop()
                                  : context.go('/mercado'),
                            ),
                            Expanded(
                              child: Text(
                                '${k.referencia} · ${k.bancoCriador}',
                                style: const TextStyle(
                                  fontSize: 17,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ),
                            Chip(label: Text(k.nivel.rotulo)),
                          ],
                        ),
                        Padding(
                          padding: const EdgeInsets.only(left: 12),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Text(
                                'CONTRIBUIÇÃO MENSAL',
                                style: TextStyle(
                                  fontSize: 11.5,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                              Text(
                                formatarKz(k.contribuicaoMensal),
                                style: tema.textTheme.displaySmall?.copyWith(
                                  color: Colors.white,
                                  fontSize: 34,
                                ),
                              ),
                              Text(
                                '${k.participantes} participantes · '
                                '${k.vagas == 1 ? 'falta 1 vaga' : 'faltam ${k.vagas} vagas'}',
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
              Padding(
                padding: const EdgeInsets.all(20),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    // Duas colunas, com a altura que o texto pedir (texto ampliado).
                    for (final par in [
                      [
                        _Dado('Duração', '${k.duracaoMeses} meses'),
                        _Dado('Banco criador', k.bancoCriador),
                      ],
                      [
                        _Dado('Início', formatarData(k.dataInicio)),
                        _Dado('Último mês', formatarMesAno(k.dataFim)),
                      ],
                    ])
                      Padding(
                        padding: const EdgeInsets.only(bottom: 10),
                        child: IntrinsicHeight(
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              Expanded(child: par[0]),
                              const SizedBox(width: 10),
                              Expanded(child: par[1]),
                            ],
                          ),
                        ),
                      ),
                    const SizedBox(height: 12),
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(16),
                        child: Column(
                          children: [
                            Align(
                              alignment: Alignment.centerLeft,
                              child: Text(
                                'O que recebes no teu mês',
                                style: tema.textTheme.titleMedium,
                              ),
                            ),
                            const SizedBox(height: 8),
                            _Linha(
                              'Cabeça (${k.participantes} × ${formatarKz(k.contribuicaoMensal)})',
                              formatarKz(k.cabeca),
                            ),
                            _Linha(
                              'Comissão, descontada',
                              '−${formatarKz(k.comissao)}',
                            ),
                            const Divider(),
                            _Linha(
                              'Recebes',
                              formatarKz(k.recebes),
                              destaque: true,
                            ),
                          ],
                        ),
                      ),
                    ),
                    if (capacidade != null &&
                        capacidade.salarioValidado > 0) ...[
                      const SizedBox(height: 12),
                      _Impacto(k: k, capacidade: capacidade),
                    ],
                    const SizedBox(height: 12),
                    const KixiCaixa(
                      texto:
                          'Sem juros: recebes o que o grupo contribui, menos a comissão. '
                          'A ordem é sorteada quando o grupo fecha.',
                    ),
                    if (!k.compativel && k.minhaCandidatura == null) ...[
                      const SizedBox(height: 12),
                      KixiCaixa(
                        tipo: KixiCaixaTipo.aviso,
                        texto: motivoBloqueio(k.motivoBloqueio),
                      ),
                    ],
                  ],
                ),
              ),
            ],
          ),
        ),
        SafeArea(
          top: false,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(20, 4, 20, 16),
            child: SizedBox(
              width: double.infinity,
              child: k.minhaCandidatura != null
                  ? OutlinedButton(
                      onPressed: () => _desistir(context, ref),
                      child: const Text('Desistir da candidatura'),
                    )
                  : FilledButton(
                      onPressed: k.compativel && k.vagas > 0
                          ? () => escolherMeses(context, ref, k)
                          : null,
                      child: const Text('Candidatar-me'),
                    ),
            ),
          ),
        ),
      ],
    );
  }
}

/// Barra "Impacto na capacidade" (mockup 08).
class _Impacto extends StatelessWidget {
  const _Impacto({required this.k, required this.capacidade});

  final KixikilaMercado k;
  final Capacidade capacidade;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final limite = capacidade.capacidadePorNivel[k.nivel] ?? 0;
    final hoje = capacidade.compromissoGlobal;
    final comEsta =
        hoje + (k.minhaCandidatura == null ? k.contribuicaoMensal : 0);
    final excede = comEsta > limite;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    'Impacto na capacidade',
                    style: tema.textTheme.titleMedium,
                  ),
                ),
                Text(
                  'Limite ${formatarKz(limite)}',
                  style: TextStyle(
                    color: tema.colorScheme.onSurfaceVariant,
                    fontSize: 12,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 10),
            ClipRRect(
              borderRadius: const BorderRadius.all(Radius.circular(3)),
              child: LinearProgressIndicator(
                value: limite == 0 ? 1 : (comEsta / limite).clamp(0, 1),
                minHeight: 8,
                color: excede ? tema.colorScheme.error : KixiCores.aviso,
                backgroundColor: tema.colorScheme.surfaceContainerHigh,
              ),
            ),
            const SizedBox(height: 8),
            Row(
              children: [
                Expanded(
                  child: Text(
                    'Hoje ${formatarKz(hoje)}',
                    style: TextStyle(
                      color: tema.colorScheme.onSurfaceVariant,
                      fontSize: 12,
                    ),
                  ),
                ),
                Text(
                  'Com esta ${formatarKz(comEsta)}',
                  style: const TextStyle(
                    fontWeight: FontWeight.w700,
                    fontSize: 12,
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

class _Dado extends StatelessWidget {
  const _Dado(this.rotulo, this.valor);

  final String rotulo;
  final String valor;

  @override
  Widget build(BuildContext context) => Card(
    margin: EdgeInsets.zero,
    child: Padding(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Text(
            rotulo.toUpperCase(),
            style: Theme.of(context).textTheme.labelSmall,
          ),
          Text(valor, style: const TextStyle(fontWeight: FontWeight.w700)),
        ],
      ),
    ),
  );
}

class _Linha extends StatelessWidget {
  const _Linha(this.rotulo, this.valor, {this.destaque = false});

  final String rotulo;
  final String valor;
  final bool destaque;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        children: [
          Expanded(
            child: Text(
              rotulo,
              style: destaque
                  ? const TextStyle(fontWeight: FontWeight.w800)
                  : TextStyle(color: tema.colorScheme.onSurfaceVariant),
            ),
          ),
          Text(
            valor,
            style: destaque
                ? TextStyle(
                    color: tema.colorScheme.primary,
                    fontWeight: FontWeight.w800,
                    fontSize: 18,
                  )
                : null,
          ),
        ],
      ),
    );
  }
}
