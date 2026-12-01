import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api/cliente_api.dart';
import 'api/problema_api.dart';
import 'auth/autenticacao.dart';
import 'auth/sessao.dart';
import 'banco/candidaturas_banco.dart';
import 'carteira/carteira.dart';
import 'config.dart';
import 'liquidacao/liquidacao.dart';
import 'mercado/mercado.dart';
import 'notificacoes/notificacoes.dart';
import 'onboarding/validacao.dart';

final configProvider = Provider<KixiConfig>((ref) => KixiConfig.doAmbiente());

final sessaoProvider = Provider<ArmazenamentoSessao>(
  (ref) => ArmazenamentoSessaoSeguro(),
);

final clienteApiProvider = Provider<ClienteApi>((ref) {
  final cliente = ClienteApi(
    config: ref.watch(configProvider),
    sessao: ref.watch(sessaoProvider),
  );
  // Refresh expirado ou revogado: a app volta ao ecrã de entrada.
  cliente.aoTerminarSessao = () =>
      ref.read(utilizadorAtualProvider.notifier).terminada();
  return cliente;
});

final autenticacaoProvider = Provider<ServicoAutenticacao>(
  (ref) => ServicoAutenticacao(
    ref.watch(clienteApiProvider),
    ref.watch(sessaoProvider),
  ),
);

final mercadoProvider = Provider<ServicoMercado>(
  (ref) => ServicoMercado(ref.watch(clienteApiProvider)),
);

final candidaturasBancoProvider = Provider<ServicoCandidaturasBanco>(
  (ref) => ServicoCandidaturasBanco(ref.watch(clienteApiProvider)),
);

/// Portal do banco: ciclos (B07, B08) e incumprimentos.
final ciclosBancoProvider = Provider<ServicoCiclosBanco>(
  (ref) => ServicoCiclosBanco(ref.watch(clienteApiProvider)),
);

/// Backoffice: painel (O01), lotes (O05, O06), exceções (O07) e balancete (O08).
final liquidacaoProvider = Provider<ServicoLiquidacao>(
  (ref) => ServicoLiquidacao(ref.watch(clienteApiProvider)),
);

/// Carteira, movimentos e comprovativos da taxa anual (ecrãs 11 e 20, RF-FAT-02).
final carteiraProvider = Provider<ServicoCarteira>(
  (ref) => ServicoCarteira(ref.watch(clienteApiProvider)),
);

/// Caixa, preferências e dispositivos (ecrãs 15 e 16, RF-NOT).
final notificacoesProvider = Provider<ServicoNotificacoes>(
  (ref) => ServicoNotificacoes(ref.watch(clienteApiProvider)),
);

final validacaoProvider = Provider<ServicoValidacao>(
  (ref) => ServicoValidacao(ref.watch(clienteApiProvider)),
);

/// Perfil do participante com a validação (GET /me). Recarrega quando muda a sessão.
final perfilProvider = FutureProvider.autoDispose<Perfil>((ref) async {
  // Sem sessão não se pede o perfil (ao sair, a página ainda se reconstrói uma vez).
  if (await ref.watch(utilizadorAtualProvider.future) == null) {
    throw const ProblemaApi(
      status: 401,
      codigo: 'sessao_invalida',
      titulo: 'Sem sessão',
    );
  }
  return ref.watch(validacaoProvider).perfil();
});

/// Quem tem a sessão aberta neste dispositivo (null = ninguém). Lido do armazenamento
/// seguro ao arrancar; a navegação das apps redireciona para a entrada quando é null.
final utilizadorAtualProvider =
    AsyncNotifierProvider<UtilizadorAtual, Utilizador?>(UtilizadorAtual.new);

class UtilizadorAtual extends AsyncNotifier<Utilizador?> {
  @override
  Future<Utilizador?> build() async {
    final sessao = ref.watch(sessaoProvider);
    // Com o refresh guardado, a sessão continua: o cliente renova o acesso quando expira.
    if (await sessao.tokenRefresh() == null) return null;
    return Utilizador.doToken(await sessao.tokenAcesso());
  }

  void entrou(Utilizador utilizador) => state = AsyncData(utilizador);

  void terminada() => state = const AsyncData(null);

  Future<void> sair() async {
    try {
      await ref.read(autenticacaoProvider).sair();
    } on Object {
      // Sem rede: os tokens locais já foram apagados; o servidor expira-os sozinho.
    }
    state = const AsyncData(null);
  }
}
