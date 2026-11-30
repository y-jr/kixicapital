import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

const papeisDaKixi = {
  Papel.kixiOperador,
  Papel.kixiFinanceiro,
  Papel.kixiCompliance,
};

/// Entrada no Backoffice: o mesmo ecrã dos operadores do banco (B01), com os textos da
/// Kixi (sem mockup próprio). TOTP obrigatório (RF-BKO-07).
class EntrarPagina extends ConsumerWidget {
  const EntrarPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) => KixiEntrarOperador(
    produto: 'Backoffice',
    titulo: 'Crie kixikilas e acompanhe',
    destaque: 'a liquidação.',
    passos: const ['Publicar kixikilas', 'Aprovar lotes', 'Fechar o razão'],
    apoio: 'Use as credenciais da Kixi Capital.',
    ajuda: 'Problemas no acesso? Contacte o administrador da Kixi.',
    aoEntrar: (email, palavraPasse, codigo) async {
      try {
        final utilizador = await ref
            .read(autenticacaoProvider)
            .entrarOperador(email, palavraPasse, codigo);
        if (!papeisDaKixi.contains(utilizador.papel)) {
          await ref.read(utilizadorAtualProvider.notifier).sair();
          return 'Esta conta não tem acesso ao Backoffice.';
        }
        ref.read(utilizadorAtualProvider.notifier).entrou(utilizador);
        return null;
      } on Object catch (e) {
        return textoErro(e);
      }
    },
  );
}
