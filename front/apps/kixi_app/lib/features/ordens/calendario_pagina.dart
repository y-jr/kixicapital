import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'mandato_pagina.dart';

/// Mockup 13 · Calendário da kixikila (RF-ORD-02). Os outros meses mostram só a posição,
/// sem nomes (RNF-13). "Pago" chega com a liquidação (S4).
class CalendarioPagina extends ConsumerWidget {
  const CalendarioPagina({super.key, required this.id});

  final String id;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final mandato = ref.watch(mandatoProvider(id));
    return Scaffold(
      appBar: AppBar(
        leading: IconButton(
          tooltip: 'Voltar',
          icon: const Icon(Icons.arrow_back),
          onPressed: () => context.go('/ordens'),
        ),
        title: Text(
          mandato.hasValue
              ? '${mandato.value!.referencia} · calendário'
              : 'Calendário',
        ),
      ),
      body: mandato.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => Padding(
          padding: const EdgeInsets.all(20),
          child: KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
        ),
        data: (m) => Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 480),
            child: ListView(
              padding: const EdgeInsets.all(20),
              children: [
                _Resumo(m: m),
                const SizedBox(height: 14),
                Card(
                  child: Padding(
                    padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
                    child: Column(
                      children: [
                        for (final (i, c) in m.calendario.indexed)
                          _Mes(
                            c: c,
                            m: m,
                            ultimo: i == m.calendario.length - 1,
                          ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 14),
                if (m.aceiteEm != null)
                  KixiCaixa(
                    texto:
                        'Mandato de débito ativo na conta ${m.banco} '
                        '${m.contaMascarada ?? ''}. Aceite a '
                        '${formatarData(m.aceiteEm!.toLocal())}.',
                  )
                else
                  const KixiCaixa(
                    tipo: KixiCaixaTipo.aviso,
                    texto: 'Falta assinares o mandato de débito.',
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _Resumo extends StatelessWidget {
  const _Resumo({required this.m});

  final Mandato m;

  @override
  Widget build(BuildContext context) {
    final rotulo = TextStyle(
      fontSize: 12,
      color: Colors.white.withValues(alpha: 0.72),
    );
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 16),
      decoration: const BoxDecoration(
        gradient: KixiGradientes.marca,
        borderRadius: BorderRadius.all(Radius.circular(16)),
      ),
      child: DefaultTextStyle.merge(
        style: const TextStyle(color: Colors.white),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('Cabeça líquida', style: rotulo),
                  Text(
                    formatarKz(m.recebes),
                    style: const TextStyle(
                      fontSize: 22,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ],
              ),
            ),
            Column(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Text('Débito mensal', style: rotulo),
                Text(
                  formatarKz(m.contribuicaoMensal),
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _Mes extends StatelessWidget {
  const _Mes({required this.c, required this.m, required this.ultimo});

  final CicloDoCalendario c;
  final Mandato m;
  final bool ultimo;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final mes = formatarMesAno(c.dataLiquidacao);
    final dia = formatarData(c.dataLiquidacao).substring(0, 5);
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            width: 28,
            child: Column(
              children: [
                CircleAvatar(
                  radius: 11,
                  backgroundColor: c.meu
                      ? KixiCores.verde500
                      : esquema.surfaceContainerHighest,
                  child: c.meu
                      ? const Icon(Icons.star, size: 13, color: Colors.white)
                      : null,
                ),
                if (!ultimo)
                  Expanded(child: Container(width: 2, color: KixiCores.linha)),
              ],
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 14),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          c.meu ? '$mes · tu' : mes,
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                        Text(
                          c.meu
                              ? '$dia · recebes ${formatarKz(m.recebes)}'
                              : '$dia · posição ${c.numero}',
                          style: TextStyle(
                            fontSize: 12.5,
                            color: esquema.onSurfaceVariant,
                          ),
                        ),
                      ],
                    ),
                  ),
                  KixiEstadoChip(c.estado),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
