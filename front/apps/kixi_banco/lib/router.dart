import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'features/auth/entrar_pagina.dart';
import 'features/candidaturas/candidaturas_pagina.dart';
import 'features/ciclos/ciclos_pagina.dart';
import 'features/validacoes/validacoes_pagina.dart';

const destinos = [
  KixiDestino(
    caminho: '/validacoes',
    rotulo: 'Validações',
    icone: Icons.verified_user_outlined,
  ),
  KixiDestino(
    caminho: '/candidaturas',
    rotulo: 'Candidaturas',
    icone: Icons.how_to_reg_outlined,
  ),
  KixiDestino(
    caminho: '/ciclos',
    rotulo: 'Ciclos',
    icone: Icons.event_repeat_outlined,
  ),
];

// TODO(auth): redirecionar para /entrar quando não houver sessão válida.
final routerProvider = Provider<GoRouter>((ref) {
  return GoRouter(
    initialLocation: '/validacoes',
    routes: [
      GoRoute(path: '/entrar', builder: (_, _) => const EntrarPagina()),
      ShellRoute(
        builder: (context, state, child) => KixiShell(
          titulo: 'Portal do Banco',
          destinos: destinos,
          caminhoAtual: state.uri.path,
          aoNavegar: context.go,
          child: child,
        ),
        routes: [
          GoRoute(
            path: '/validacoes',
            builder: (_, _) => const ValidacoesPagina(),
          ),
          GoRoute(
            path: '/candidaturas',
            builder: (_, _) => const CandidaturasPagina(),
          ),
          GoRoute(path: '/ciclos', builder: (_, _) => const CiclosPagina()),
        ],
      ),
    ],
  );
});
