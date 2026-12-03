import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

final taxasProvider = FutureProvider.autoDispose<List<ComprovativoTaxa>>((ref) {
  ref.exigirSessao();
  return ref.watch(carteiraProvider).taxas();
});

/// RF-FAT-02 · Comprovativos da taxa anual (sem mockup próprio; abre-se da carteira). É o
/// comprovativo do débito, não a fatura certificada (fora do MVP).
class TaxasPagina extends ConsumerWidget {
  const TaxasPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final taxas = ref.watch(taxasProvider);
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: () => context.go('/carteira'),
            icon: const Icon(Icons.arrow_back, size: 16),
            label: const Text('Carteira'),
          ),
        ),
        Semantics(
          header: true,
          child: Text('Taxa anual', style: tema.textTheme.headlineSmall),
        ),
        const SizedBox(height: 4),
        Text(
          'Comprovativos dos débitos da taxa anual, com o IVA à parte.',
          style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
        ),
        const SizedBox(height: 16),
        taxas.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (lista) => lista.isEmpty
              ? const Padding(
                  padding: EdgeInsets.all(24),
                  child: Text(
                    'Ainda não há taxa anual. É cobrada no aniversário da '
                    'primeira kixikila ativa.',
                  ),
                )
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    for (final t in lista) ...[
                      ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 560),
                        child: _Comprovativo(taxa: t),
                      ),
                      const SizedBox(height: 12),
                    ],
                  ],
                ),
        ),
      ],
    );
  }
}

class _Comprovativo extends StatelessWidget {
  const _Comprovativo({required this.taxa});

  final ComprovativoTaxa taxa;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final t = taxa;
    Widget linha(String rotulo, String valor) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        children: [
          Expanded(
            child: Text(
              rotulo,
              style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
            ),
          ),
          Flexible(
            child: Text(
              valor,
              textAlign: TextAlign.right,
              style: const TextStyle(fontWeight: FontWeight.w700),
            ),
          ),
        ],
      ),
    );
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
                    'Comprovativo · taxa anual ${t.ano}',
                    style: tema.textTheme.titleMedium,
                  ),
                ),
                KixiEstadoChip(t.estado),
              ],
            ),
            const SizedBox(height: 8),
            linha('Valor sem IVA', formatarKz(t.base)),
            linha('IVA', formatarKz(t.iva)),
            linha('Total', formatarKz(t.valor)),
            linha('Vencimento', formatarData(t.venceEm)),
            if (t.pagaEm != null)
              linha('Debitada a', formatarData(t.pagaEm!.toLocal())),
            if (t.contaMascarada != null) linha('Conta', t.contaMascarada!),
            if (t.referencia != null)
              linha('Referência do débito', t.referencia!),
            if (t.tentativas > 1) linha('Tentativas', '${t.tentativas}'),
            if (t.estado == 'em_atraso' || t.estado == 'falhou') ...[
              const SizedBox(height: 8),
              const KixiCaixa(
                tipo: KixiCaixaTipo.aviso,
                texto:
                    'O débito não foi feito. Enquanto a taxa estiver por pagar, '
                    'não podes fazer novas candidaturas. Confirma o saldo da conta.',
              ),
            ],
          ],
        ),
      ),
    );
  }
}
