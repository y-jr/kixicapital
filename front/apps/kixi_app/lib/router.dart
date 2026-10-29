import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'features/auth/entrar_pagina.dart';
import 'features/auth/registo_pagina.dart';
import 'features/carteira/carteira_pagina.dart';
import 'features/mercado/mercado_pagina.dart';
import 'features/ordens/ordens_pagina.dart';
import 'features/perfil/perfil_pagina.dart';

const destinos = [
  KixiDestino(
    caminho: '/mercado',
    rotulo: 'Mercado',
    icone: Icons.storefront_outlined,
  ),
  KixiDestino(
    caminho: '/carteira',
    rotulo: 'Carteira',
    icone: Icons.account_balance_wallet_outlined,
  ),
  KixiDestino(
    caminho: '/ordens',
    rotulo: 'Ordens',
    icone: Icons.list_alt_outlined,
  ),
  KixiDestino(
    caminho: '/perfil',
    rotulo: 'Perfil',
    icone: Icons.person_outline,
  ),
];

// TODO(auth): redirecionar para /entrar quando não houver sessão válida.
final routerProvider = Provider<GoRouter>((ref) {
  return GoRouter(
    initialLocation: '/mercado',
    routes: [
      GoRoute(path: '/entrar', builder: (_, _) => const EntrarPagina()),
      GoRoute(path: '/registo', builder: (_, _) => const RegistoPagina()),
      ShellRoute(
        builder: (context, state, child) => KixiShell(
          titulo: 'Kixi Capital',
          destinos: destinos,
          caminhoAtual: state.uri.path,
          aoNavegar: context.go,
          child: child,
        ),
        routes: [
          GoRoute(path: '/mercado', builder: (_, _) => const MercadoPagina()),
          GoRoute(path: '/carteira', builder: (_, _) => const CarteiraPagina()),
          GoRoute(path: '/ordens', builder: (_, _) => const OrdensPagina()),
          GoRoute(path: '/perfil', builder: (_, _) => const PerfilPagina()),
        ],
      ),
    ],
  );
});
