import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Abre a ligação do convite (`/convite#token=…`, RF-BKO-07). **Sem mockup.** O token vem
/// no fragmento (#), que o browser nunca envia ao servidor web.
class ConvitePagina extends ConsumerStatefulWidget {
  const ConvitePagina({super.key, required this.fragmento});

  final String fragmento;

  @override
  ConsumerState<ConvitePagina> createState() => _ConvitePaginaState();
}

class _ConvitePaginaState extends ConsumerState<ConvitePagina> {
  late final String _token =
      Uri.splitQueryString(widget.fragmento)['token'] ?? '';

  @override
  void initState() {
    super.initState();
    // Tira o token da barra de endereço e do histórico do browser, sem navegar.
    SystemNavigator.routeInformationUpdated(
      uri: Uri(path: '/convite'),
      replace: true,
    );
  }

  Future<KixiConviteVisto> _abrir() async {
    if (_token.isEmpty) {
      throw const ProblemaApi(
        status: 400,
        codigo: 'ligacao_invalida',
        titulo: 'Ligação inválida',
      );
    }
    final c = await ref.read(autenticacaoProvider).abrirConvite(_token);
    return KixiConviteVisto(nome: c.nome, email: c.email, chave: c.chave);
  }

  @override
  Widget build(BuildContext context) => KixiAceitarConvite(
    produto: 'Portal do Banco',
    abrir: _abrir,
    aceitar: (palavraPasse, codigo) => ref
        .read(autenticacaoProvider)
        .aceitarConvite(_token, palavraPasse, codigo),
    textoErro: textoErro,
    aoConcluir: () => context.go('/entrar'),
  );
}
