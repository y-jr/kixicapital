import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'comum.dart';

/// Abre a ligação do e-mail (`/verificar-email#token=…`, RF-AUT-02). **Sem mockup.**
/// O token vem no fragmento (#), que o browser nunca envia ao servidor web.
class VerificarEmailPagina extends ConsumerStatefulWidget {
  const VerificarEmailPagina({super.key, required this.fragmento});

  final String fragmento;

  @override
  ConsumerState<VerificarEmailPagina> createState() =>
      _VerificarEmailPaginaState();
}

class _VerificarEmailPaginaState extends ConsumerState<VerificarEmailPagina> {
  late final Future<void> _verificacao = _verificar();

  Future<void> _verificar() {
    final token = Uri.splitQueryString(widget.fragmento)['token'];
    // Tira o token da barra de endereço e do histórico do browser, sem navegar.
    SystemNavigator.routeInformationUpdated(
      uri: Uri(path: '/verificar-email'),
      replace: true,
    );
    if (token == null || token.isEmpty) {
      return Future.error(
        const ProblemaApi(
          status: 400,
          codigo: 'ligacao_invalida',
          titulo: 'Ligação inválida',
        ),
      );
    }
    return ref.read(autenticacaoProvider).verificarEmail(token);
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<void>(
    future: _verificacao,
    builder: (context, estado) {
      final aEsperar = estado.connectionState != ConnectionState.done;
      return PaginaAuth(
        aoVoltar: () => context.go('/'),
        filhos: [
          if (aEsperar)
            const Center(child: CircularProgressIndicator())
          else if (estado.hasError) ...[
            const CabecalhoAuth(titulo: 'Não foi possível confirmar'),
            const SizedBox(height: 16),
            KixiCaixa(
              texto: textoErro(estado.error!),
              tipo: KixiCaixaTipo.erro,
            ),
          ] else ...[
            const CabecalhoAuth(
              titulo: 'E-mail confirmado',
              texto: 'Obrigado. O teu e-mail está confirmado.',
            ),
          ],
        ],
        rodape: [
          if (!aEsperar)
            FilledButton(
              onPressed: () => context.go('/entrar'),
              child: const Text('Continuar'),
            ),
        ],
      );
    },
  );
}
