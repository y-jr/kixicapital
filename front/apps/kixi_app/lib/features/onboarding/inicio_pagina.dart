import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Depois de entrar: participante validado vai para o mercado; os outros veem o estado da
/// validação (mockup 06).
class InicioPagina extends ConsumerWidget {
  const InicioPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.listen(perfilProvider, (_, perfil) {
      final dados = perfil.value;
      if (dados != null) {
        context.go(dados.validado ? '/mercado' : '/validacao');
      }
    });
    final perfil = ref.watch(perfilProvider);
    return Scaffold(
      body: Center(
        child: perfil.hasError
            ? Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    KixiCaixa(
                      texto: textoErro(perfil.error!),
                      tipo: KixiCaixaTipo.erro,
                    ),
                    const SizedBox(height: 16),
                    FilledButton(
                      onPressed: () => ref.invalidate(perfilProvider),
                      child: const Text('Tentar de novo'),
                    ),
                  ],
                ),
              )
            : const KixiLogo(altura: 40),
      ),
    );
  }
}
