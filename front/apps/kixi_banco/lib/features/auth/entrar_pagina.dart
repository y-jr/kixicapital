import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

const papeisDoBanco = {Papel.bancoAnalista, Papel.bancoSupervisor};

/// Mockup B01 · Entrar (operador do banco), RF-BKO-07, TC-19.
class EntrarPagina extends ConsumerWidget {
  const EntrarPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) => KixiEntrarOperador(
    produto: 'Portal do Banco',
    titulo: 'Valide clientes e acompanhe',
    destaque: 'cada ciclo.',
    passos: const [
      'Validar clientes',
      'Aprovar candidaturas',
      'Acompanhar ciclos',
    ],
    apoio: 'Use as credenciais do seu banco.',
    ajuda: 'Problemas no acesso? Contacte o supervisor do seu banco.',
    aoEntrar: (email, palavraPasse, codigo) => entrarOperador(
      ref,
      email,
      palavraPasse,
      codigo,
      papeisDoBanco,
      'Esta conta não tem acesso ao Portal do Banco.',
    ),
  );
}

/// Entra e confirma o papel; um papel de outra app termina a sessão logo.
Future<String?> entrarOperador(
  WidgetRef ref,
  String email,
  String palavraPasse,
  String codigo,
  Set<Papel> papeis,
  String semAcesso,
) async {
  try {
    final utilizador = await ref
        .read(autenticacaoProvider)
        .entrarOperador(email, palavraPasse, codigo);
    if (!papeis.contains(utilizador.papel)) {
      await ref.read(utilizadorAtualProvider.notifier).sair();
      return semAcesso;
    }
    ref.read(utilizadorAtualProvider.notifier).entrou(utilizador);
    return null;
  } on Object catch (e) {
    return textoErro(e);
  }
}
