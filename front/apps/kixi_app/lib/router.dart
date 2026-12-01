import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'features/auth/boas_vindas_pagina.dart';
import 'features/auth/codigo_pagina.dart';
import 'features/auth/entrar_pagina.dart';
import 'features/auth/recuperar_pagina.dart';
import 'features/auth/registo_pagina.dart';
import 'features/auth/verificar_email_pagina.dart';
import 'features/carteira/carteira_pagina.dart';
import 'features/carteira/taxas_pagina.dart';
import 'features/mercado/candidatura_enviada_pagina.dart';
import 'features/mercado/kixikila_pagina.dart';
import 'features/mercado/mercado_pagina.dart';
import 'features/notificacoes/notificacoes_pagina.dart';
import 'features/onboarding/inicio_pagina.dart';
import 'features/onboarding/validacao_pagina.dart';
import 'features/ordens/calendario_pagina.dart';
import 'features/ordens/mandato_pagina.dart';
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

/// Rotas abertas sem sessão (mockups 01 a 05, recuperação, verificação do e-mail).
const _publicas = [
  '/',
  '/entrar',
  '/registo',
  '/recuperar',
  '/verificar-email',
];

bool _publica(String caminho) => _publicas.any(
  (p) => caminho == p || (p != '/' && caminho.startsWith('$p/')),
);

/// Sem sessão, só as rotas públicas; com sessão, as rotas de entrada levam ao mercado
/// (o ecrã 06, validação bancária, é do S1). A verificação do e-mail serve aos dois.
String? redirecionar(AsyncValue<Utilizador?> sessao, Uri uri) {
  final caminho = uri.path;
  if (sessao.isLoading && !sessao.hasValue) {
    return caminho == '/a-carregar'
        ? null
        : Uri(
            path: '/a-carregar',
            queryParameters: {'para': uri.toString()},
          ).toString();
  }
  final entrou = sessao.value?.papel == Papel.participante;
  if (caminho == '/a-carregar') {
    final destino = uri.queryParameters['para'];
    if (destino != null && destino != '/a-carregar') {
      return redirecionar(sessao, Uri.parse(destino)) ?? destino;
    }
    return entrou ? '/inicio' : '/';
  }
  if (caminho == '/verificar-email') return null;
  if (!entrou && !_publica(caminho)) return '/';
  // Ao entrar, o /inicio decide entre o mercado e o estado da validação (mockup 06).
  if (entrou && _publica(caminho)) return '/inicio';
  return null;
}

final routerProvider = Provider<GoRouter>((ref) {
  final mudou = ValueNotifier<int>(0);
  ref
    ..listen(utilizadorAtualProvider, (_, _) => mudou.value++)
    ..onDispose(mudou.dispose);

  return GoRouter(
    initialLocation: '/mercado',
    refreshListenable: mudou,
    redirect: (context, state) =>
        redirecionar(ref.read(utilizadorAtualProvider), state.uri),
    routes: [
      GoRoute(
        path: '/a-carregar',
        builder: (_, _) =>
            const Scaffold(body: Center(child: KixiLogo(altura: 40))),
      ),
      GoRoute(path: '/', builder: (_, _) => const BoasVindasPagina()),
      GoRoute(path: '/inicio', builder: (_, _) => const InicioPagina()),
      GoRoute(path: '/validacao', builder: (_, _) => const ValidacaoPagina()),
      GoRoute(
        path: '/kixikila/:id',
        builder: (_, state) => KixikilaPagina(id: state.pathParameters['id']!),
        routes: [
          GoRoute(
            path: 'enviada',
            redirect: (_, state) =>
                state.extra is (KixikilaMercado, Candidatura)
                ? null
                : '/kixikila/${state.pathParameters['id']}',
            builder: (_, state) {
              final (kixikila, candidatura) =
                  state.extra! as (KixikilaMercado, Candidatura);
              return CandidaturaEnviadaPagina(
                kixikila: kixikila,
                candidatura: candidatura,
              );
            },
          ),
        ],
      ),
      // Ecrãs 14 e 13: só o próprio participante (a API devolve 404 aos outros).
      GoRoute(
        path: '/participacao/:id/mandato',
        builder: (_, state) => MandatoPagina(id: state.pathParameters['id']!),
      ),
      // Ecrã 15: fora do menu, com o "voltar" do mockup.
      GoRoute(
        path: '/notificacoes',
        builder: (_, _) => const NotificacoesPagina(),
      ),
      GoRoute(
        path: '/participacao/:id/calendario',
        builder: (_, state) =>
            CalendarioPagina(id: state.pathParameters['id']!),
      ),
      GoRoute(
        path: '/entrar',
        builder: (_, state) => EntrarPagina(aviso: state.extra as String?),
        routes: [_rotaCodigo],
      ),
      GoRoute(
        path: '/registo',
        builder: (_, _) => const RegistoPagina(),
        routes: [_rotaCodigo],
      ),
      GoRoute(
        path: '/recuperar',
        builder: (_, _) => const RecuperarPagina(),
        routes: [_rotaCodigo],
      ),
      GoRoute(
        path: '/verificar-email',
        builder: (_, state) => VerificarEmailPagina(
          // Na web, o fragmento (#token=…) também está em Uri.base.
          fragmento: state.uri.fragment.isNotEmpty
              ? state.uri.fragment
              : Uri.base.fragment,
        ),
      ),
      ShellRoute(
        builder: (context, state, child) => KixiShell(
          titulo: 'Kixi Capital',
          destinos: destinos,
          caminhoAtual: state.uri.path,
          aoNavegar: context.go,
          acoes: const [SinoNotificacoes()],
          child: child,
        ),
        routes: [
          GoRoute(path: '/mercado', builder: (_, _) => const MercadoPagina()),
          GoRoute(
            path: '/carteira',
            builder: (_, _) => const CarteiraPagina(),
            routes: [
              // RF-FAT-02: os comprovativos da taxa anual.
              GoRoute(path: 'taxas', builder: (_, _) => const TaxasPagina()),
            ],
          ),
          GoRoute(path: '/ordens', builder: (_, _) => const OrdensPagina()),
          GoRoute(path: '/perfil', builder: (_, _) => const PerfilPagina()),
        ],
      ),
    ],
  );
});

/// O ecrã 03 precisa do desafio; ao recarregar a página (web) perde-o e volta atrás.
final _rotaCodigo = GoRoute(
  path: 'codigo',
  redirect: (_, state) => state.extra is PedidoCodigo
      ? null
      : state.uri.path.replaceFirst(RegExp(r'/codigo$'), ''),
  builder: (_, state) => CodigoPagina(pedido: state.extra! as PedidoCodigo),
);
