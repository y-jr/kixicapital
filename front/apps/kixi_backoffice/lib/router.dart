import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'features/auditoria/auditoria_pagina.dart';
import 'features/auth/entrar_pagina.dart';
import 'features/excecoes/excecoes_pagina.dart';
import 'features/kixikilas/kixikilas_pagina.dart';
import 'features/lotes/lotes_pagina.dart';
import 'features/parametros/parametros_pagina.dart';
import 'features/razao/razao_pagina.dart';

const destinos = [
  KixiDestino(
    caminho: '/kixikilas',
    rotulo: 'Kixikilas',
    icone: Icons.groups_outlined,
  ),
  KixiDestino(
    caminho: '/lotes',
    rotulo: 'Lotes',
    icone: Icons.inventory_2_outlined,
  ),
  KixiDestino(
    caminho: '/excecoes',
    rotulo: 'Exceções',
    icone: Icons.report_problem_outlined,
  ),
  KixiDestino(
    caminho: '/razao',
    rotulo: 'Razão',
    icone: Icons.account_balance_outlined,
  ),
  KixiDestino(
    caminho: '/auditoria',
    rotulo: 'Auditoria',
    icone: Icons.policy_outlined,
  ),
  KixiDestino(
    caminho: '/parametros',
    rotulo: 'Parâmetros',
    icone: Icons.tune_outlined,
  ),
];

// TODO(auth): redirecionar para /entrar quando não houver sessão válida.
final routerProvider = Provider<GoRouter>((ref) {
  return GoRouter(
    initialLocation: '/kixikilas',
    routes: [
      GoRoute(path: '/entrar', builder: (_, _) => const EntrarPagina()),
      ShellRoute(
        builder: (context, state, child) => KixiShell(
          titulo: 'Backoffice Kixi',
          destinos: destinos,
          caminhoAtual: state.uri.path,
          aoNavegar: context.go,
          child: child,
        ),
        routes: [
          GoRoute(
            path: '/kixikilas',
            builder: (_, _) => const KixikilasPagina(),
          ),
          GoRoute(path: '/lotes', builder: (_, _) => const LotesPagina()),
          GoRoute(path: '/excecoes', builder: (_, _) => const ExcecoesPagina()),
          GoRoute(path: '/razao', builder: (_, _) => const RazaoPagina()),
          GoRoute(
            path: '/auditoria',
            builder: (_, _) => const AuditoriaPagina(),
          ),
          GoRoute(
            path: '/parametros',
            builder: (_, _) => const ParametrosPagina(),
          ),
        ],
      ),
    ],
  );
});
