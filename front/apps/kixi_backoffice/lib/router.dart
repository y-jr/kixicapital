import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'features/administracao/administracao_pagina.dart';
import 'features/auditoria/auditoria_pagina.dart';
import 'features/auth/convite_pagina.dart';
import 'features/auth/entrar_pagina.dart';
import 'features/excecoes/excecoes_pagina.dart';
import 'features/kixikilas/kixikilas_pagina.dart';
import 'features/kixikilas/nova_kixikila_pagina.dart';
import 'features/kixikilas/ordem_pagina.dart';
import 'features/lotes/lote_pagina.dart';
import 'features/lotes/lotes_pagina.dart';
import 'features/painel/painel_pagina.dart';
import 'features/parametros/parametros_pagina.dart';
import 'features/razao/razao_pagina.dart';
import 'features/relatorios/relatorios_pagina.dart';

/// Todos os destinos do Backoffice; cada papel vê só os seus ([destinosDe]).
const destinos = [
  KixiDestino(
    caminho: '/painel',
    rotulo: 'Painel',
    icone: Icons.dashboard_outlined,
  ),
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
    caminho: '/relatorios',
    rotulo: 'Relatórios',
    icone: Icons.summarize_outlined,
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
  KixiDestino(
    caminho: '/administracao',
    rotulo: 'Operadores e bancos',
    icone: Icons.manage_accounts_outlined,
  ),
];

/// O menu de cada papel (secção 3). A API recusa o resto de qualquer forma (403); aqui só
/// se esconde o que o papel não usa.
const _caminhosPorPapel = {
  Papel.kixiOperador: {
    '/painel',
    '/kixikilas',
    '/relatorios',
    '/parametros',
    '/administracao',
  },
  Papel.kixiFinanceiro: {
    '/painel',
    '/lotes',
    '/excecoes',
    '/razao',
    '/relatorios',
  },
  // RF-BKO-07: o Compliance consulta operadores, bancos e propostas (não propõe).
  Papel.kixiCompliance: {'/painel', '/razao', '/auditoria', '/administracao'},
};

/// O primeiro segmento do caminho: "/lotes/abc" → "/lotes".
String _raiz(String caminho) {
  final partes = caminho.split('/').where((p) => p.isNotEmpty);
  return partes.isEmpty ? '/' : '/${partes.first}';
}

/// O papel pode abrir este caminho (e as páginas por baixo dele).
bool podeAbrir(Papel? papel, String caminho) =>
    _caminhosPorPapel[papel]?.contains(_raiz(caminho)) ?? false;

/// Os destinos do menu do papel, pela ordem de [destinos].
List<KixiDestino> destinosDe(Papel? papel) => [
  for (final d in destinos)
    if (podeAbrir(papel, d.caminho)) d,
];

/// Sem sessão de um operador da Kixi, só a entrada; com sessão, a entrada leva ao painel
/// (O01). Um caminho fora do papel volta ao painel.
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
  final entrou = papeisDaKixi.contains(sessao.value?.papel);
  if (caminho == '/a-carregar') {
    final destino = uri.queryParameters['para'];
    if (entrou && destino != null && destino != '/entrar') return destino;
    return entrou ? '/painel' : '/entrar';
  }
  if (!entrou && caminho != '/entrar') return '/entrar';
  if (entrou &&
      caminho != '/entrar' &&
      !podeAbrir(sessao.value?.papel, caminho)) {
    return '/painel';
  }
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
          titulo: 'Backoffice Kixi',
          destinos: destinosDe(ref.read(utilizadorAtualProvider).value?.papel),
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
          GoRoute(
            path: '/kixikilas',
            builder: (_, _) => const KixikilasPagina(),
            routes: [
              GoRoute(
                path: 'nova',
                builder: (_, _) => const NovaKixikilaPagina(),
              ),
              GoRoute(
                path: ':id/ordem',
                builder: (_, state) =>
                    OrdemPagina(id: state.pathParameters['id']!),
              ),
            ],
          ),
          GoRoute(path: '/painel', builder: (_, _) => const PainelPagina()),
          GoRoute(
            path: '/lotes',
            builder: (_, _) => const LotesPagina(),
            routes: [
              GoRoute(
                path: ':id',
                builder: (_, state) =>
                    LotePagina(id: state.pathParameters['id']!),
              ),
            ],
          ),
          GoRoute(path: '/excecoes', builder: (_, _) => const ExcecoesPagina()),
          GoRoute(path: '/razao', builder: (_, _) => const RazaoPagina()),
          // RF-BKO-05: Operador e Financeiro (a API recusa os outros papéis).
          GoRoute(
            path: '/relatorios',
            builder: (_, _) => const RelatoriosPagina(),
          ),
          GoRoute(
            path: '/auditoria',
            builder: (_, _) => const AuditoriaPagina(),
          ),
          GoRoute(
            path: '/parametros',
            builder: (_, _) => const ParametrosPagina(),
          ),
          GoRoute(
            path: '/administracao',
            builder: (_, _) => const AdministracaoPagina(),
          ),
        ],
      ),
    ],
  );
});
