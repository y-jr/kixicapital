import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

final painelProvider = FutureProvider.autoDispose<PainelBanco>(
  (ref) => ref.watch(candidaturasBancoProvider).painel(),
);

const _diasDaSemana = [
  'segunda-feira',
  'terça-feira',
  'quarta-feira',
  'quinta-feira',
  'sexta-feira',
  'sábado',
  'domingo',
];

/// Mockup B02 · Painel do banco (parcial). As contribuições do mês e o próximo ciclo
/// chegam com a liquidação (RF-BKO-02, S4); o "Exportar relatório" é do RF-BKO-05.
class PainelPagina extends ConsumerWidget {
  const PainelPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final hoje = DateTime.now();
    final painel = ref.watch(painelProvider);
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Semantics(
          header: true,
          child: Text('Painel', style: tema.textTheme.headlineSmall),
        ),
        const SizedBox(height: 4),
        Text(
          '${_diasDaSemana[hoje.weekday - 1]}, ${formatarData(hoje)}',
          style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
        ),
        const SizedBox(height: 20),
        painel.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (p) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Wrap(
                spacing: 16,
                runSpacing: 16,
                children: [
                  _Kpi(
                    icone: Icons.verified_user_outlined,
                    valor: p.validacoesPendentes,
                    rotulo: 'Validações pendentes',
                    aoTocar: () => context.go('/validacoes'),
                  ),
                  _Kpi(
                    icone: Icons.how_to_reg_outlined,
                    valor: p.candidaturasPendentes,
                    rotulo: 'Candidaturas pendentes',
                    aoTocar: () => context.go('/candidaturas'),
                  ),
                  _Kpi(
                    icone: Icons.person_outline,
                    valor: p.clientesAtivos,
                    rotulo: 'Clientes ativos na Kixi',
                  ),
                ],
              ),
              const SizedBox(height: 20),
              ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 640),
                child: Card(
                  child: Padding(
                    padding: const EdgeInsets.all(18),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(
                          'Prazos a terminar',
                          style: tema.textTheme.titleMedium,
                        ),
                        const SizedBox(height: 8),
                        if (p.prazos.isEmpty)
                          const Padding(
                            padding: EdgeInsets.symmetric(vertical: 12),
                            child: Text('Nada por decidir.'),
                          ),
                        for (final prazo in p.prazos) _Prazo(prazo: prazo),
                      ],
                    ),
                  ),
                ),
              ),
            ],
          ),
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
    this.aoTocar,
  });

  final IconData icone;
  final int valor;
  final String rotulo;
  final VoidCallback? aoTocar;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    return SizedBox(
      width: 240,
      child: Card(
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: aoTocar,
          child: Padding(
            padding: const EdgeInsets.all(18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(icone, color: tema.colorScheme.primary),
                const SizedBox(height: 10),
                Text(
                  '$valor',
                  style: tema.textTheme.headlineMedium?.copyWith(
                    fontWeight: FontWeight.w800,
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
      ),
    );
  }
}

class _Prazo extends StatelessWidget {
  const _Prazo({required this.prazo});

  final PrazoPainel prazo;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final validacao = prazo.tipo == 'validacao';
    final hoje = DateUtils.dateOnly(DateTime.now());
    final dias = DateUtils.dateOnly(prazo.prazo).difference(hoje).inDays;
    final urgente = dias <= 0;
    return ListTile(
      contentPadding: EdgeInsets.zero,
      onTap: () =>
          context.go(validacao ? '/validacoes/${prazo.id}' : '/candidaturas'),
      leading: CircleAvatar(
        backgroundColor: urgente
            ? esquema.errorContainer
            : KixiCores.avisoClaro,
        child: Icon(
          validacao ? Icons.schedule : Icons.groups_outlined,
          size: 18,
          color: urgente ? esquema.onErrorContainer : KixiCores.aviso,
        ),
      ),
      title: Text(
        validacao
            ? 'Validação · ${prazo.cliente}'
            : 'Candidatura · ${prazo.cliente} · ${prazo.referencia}',
        style: const TextStyle(fontWeight: FontWeight.w600),
      ),
      subtitle: Text(
        'Pedido ${formatarData(prazo.pedidoEm.toLocal()).substring(0, 5)} · '
        'termina ${formatarData(prazo.prazo).substring(0, 5)}',
      ),
      trailing: Text(
        urgente ? 'Hoje' : '$dias ${dias == 1 ? 'dia' : 'dias'}',
        style: TextStyle(
          fontWeight: FontWeight.w700,
          color: urgente ? esquema.error : KixiCores.aviso,
        ),
      ),
    );
  }
}
