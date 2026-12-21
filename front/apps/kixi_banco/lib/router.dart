import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'features/auth/convite_pagina.dart';
import 'features/auth/entrar_pagina.dart';
import 'features/candidaturas/candidaturas_pagina.dart';
import 'features/ciclos/ciclo_detalhe_pagina.dart';
import 'features/ciclos/ciclos_pagina.dart';
import 'features/painel/painel_pagina.dart';
import 'features/validacoes/validacao_detalhe_pagina.dart';
import 'features/validacoes/validacoes_pagina.dart';

const destinos = [
  KixiDestino(
    caminho: '/painel',
    rotulo: 'Painel',
    icone: Icons.dashboard_outlined,
  ),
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

/// Sem sessão de um operador de banco, só o B01; com sessão, o B01 leva ao painel (B02).
String? redirecionar(AsyncValue<Utilizador?> sessao, Uri uri) {
  final caminho = uri.path;
  // RF-BKO-07: o convite abre-se sem sessão (e sem esperar por ela: o token vai no
  // fragmento e não deve passar para outro URL).
  if (caminho == '/convite') return null;
  if (sessao.isLoading && !sessao.hasValue) {
    return caminho == '/a-carregar'
        ? null
        : Uri(
            path: '/a-carregar',
            queryParameters: {'para': uri.toString()},
          ).toString();
  }
  final entrou = papeisDoBanco.contains(sessao.value?.papel);
  if (caminho == '/a-carregar') {
    final destino = uri.queryParameters['para'];
    if (entrou && destino != null && destino != '/entrar') return destino;
    return entrou ? '/painel' : '/entrar';
  }
  if (!entrou && caminho != '/entrar') return '/entrar';
  if (entrou && caminho == '/entrar') return '/painel';
  return null;
}

final routerProvider = Provider<GoRouter>((ref) {
  final mudou = ValueNotifier<int>(0);
  ref
    ..listen(utilizadorAtualProvider, (_, _) => mudou.value++)
    ..onDispose(mudou.dispose);

  return GoRouter(
    initialLocation: '/painel',
    refreshListenable: mudou,
    redirect: (context, state) =>
        redirecionar(ref.read(utilizadorAtualProvider), state.uri),
    routes: [
      GoRoute(
        path: '/a-carregar',
        builder: (_, _) =>
            const Scaffold(body: Center(child: KixiLogo(altura: 40))),
      ),
      GoRoute(path: '/entrar', builder: (_, _) => const EntrarPagina()),
      GoRoute(
        path: '/convite',
        builder: (_, state) => ConvitePagina(
          // Na web, o fragmento (#token=…) também está em Uri.base.
          fragmento: state.uri.fragment.isNotEmpty
              ? state.uri.fragment
              : Uri.base.fragment,
        ),
      ),
      ShellRoute(
        builder: (context, state, child) => KixiShell(
          titulo: 'Portal do Banco',
          destinos: destinos,
          caminhoAtual: state.uri.path,
          aoNavegar: context.go,
          acoes: [
            IconButton(
              tooltip: 'Terminar sessão',
              icon: const Icon(Icons.logout),
              onPressed: () =>
                  ref.read(utilizadorAtualProvider.notifier).sair(),
            ),
          ],
          child: child,
        ),
        routes: [
          GoRoute(path: '/painel', builder: (_, _) => const PainelPagina()),
          GoRoute(
            path: '/validacoes',
            builder: (_, _) => const ValidacoesPagina(),
            routes: [
              GoRoute(
                path: ':id',
                builder: (_, state) =>
                    ValidacaoDetalhePagina(id: state.pathParameters['id']!),
              ),
            ],
          ),
          GoRoute(
            path: '/candidaturas',
            builder: (_, _) => const CandidaturasPagina(),
          ),
          GoRoute(
            path: '/ciclos',
            builder: (_, _) => const CiclosPagina(),
            routes: [
              GoRoute(
                path: ':id',
                builder: (_, state) =>
                    CicloDetalhePagina(id: state.pathParameters['id']!),
              ),
            ],
          ),
        ],
      ),
    ],
  );
});
