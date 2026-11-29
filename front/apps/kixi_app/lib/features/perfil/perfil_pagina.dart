import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Mockup 16 · Perfil e segurança. Por agora só "Terminar sessão" (RNF-08); o resto é do
/// S1 e do S5.
class PerfilPagina extends ConsumerWidget {
  const PerfilPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Column(
      children: [
        const Expanded(
          child: KixiPaginaPorConstruir(
            titulo: 'Perfil',
            requisitos: ['RF-ONB-05', 'RF-NOT-03', 'RF-AUT-07'],
          ),
        ),
        Padding(
          padding: const EdgeInsets.all(24),
          child: OutlinedButton.icon(
            icon: const Icon(Icons.logout),
            label: const Text('Terminar sessão'),
            onPressed: () => ref.read(utilizadorAtualProvider.notifier).sair(),
          ),
        ),
      ],
    );
  }
}
