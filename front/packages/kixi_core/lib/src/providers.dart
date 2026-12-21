import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'administracao/administracao.dart';
import 'api/cliente_api.dart';
import 'auditoria/auditoria.dart';
import 'auth/autenticacao.dart';
import 'auth/dados_da_sessao.dart';
import 'auth/sessao.dart';
import 'banco/candidaturas_banco.dart';
import 'carteira/carteira.dart';
import 'config.dart';
import 'liquidacao/liquidacao.dart';
import 'mercado/mercado.dart';
import 'notificacoes/notificacoes.dart';
import 'onboarding/validacao.dart';
import 'relatorios/relatorios.dart';

final configProvider = Provider<KixiConfig>((ref) => KixiConfig.doAmbiente());

final sessaoProvider = Provider<ArmazenamentoSessao>(
  (ref) =>
      ArmazenamentoSessaoSeguro(web: ref.watch(configProvider).refreshEmCookie),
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

/// Os bancos aderentes (GET /bancos, público): filtros e formulários.
final listaBancosProvider = FutureProvider.autoDispose<List<Banco>>(
  (ref) => ref.watch(autenticacaoProvider).bancos(),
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

/// Backoffice: parâmetros (O10), operadores, bancos e propostas (RF-BKO-03, RF-BKO-07).
final administracaoProvider = Provider<ServicoAdministracao>(
  (ref) => ServicoAdministracao(ref.watch(clienteApiProvider)),
);

/// Backoffice: auditoria (O09, RF-BKO-06).
final auditoriaProvider = Provider<ServicoAuditoria>(
  (ref) => ServicoAuditoria(ref.watch(clienteApiProvider)),
);

/// Backoffice: relatórios (RF-BKO-05).
final relatoriosProvider = Provider<ServicoRelatorios>(
  (ref) => ServicoRelatorios(ref.watch(clienteApiProvider)),
);

final validacaoProvider = Provider<ServicoValidacao>(
  (ref) => ServicoValidacao(ref.watch(clienteApiProvider)),
);

/// Perfil do participante com a validação (GET /me). Recarrega quando muda a sessão.
final perfilProvider = FutureProvider.autoDispose<Perfil>((ref) async {
  // Sem sessão não se pede o perfil (ao sair, a página ainda se reconstrói uma vez).
  if (await ref.watch(utilizadorAtualProvider.future) == null) throw semSessao;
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
    final api = ref.watch(clienteApiProvider);
    // Web: o refresh está no cookie HttpOnly. Ao abrir ou recarregar a página pede-se um
    // token de acesso com ele; sem cookie (ou depois de sair) fica sem sessão.
    if (api.refreshEmCookie) {
      return Utilizador.doToken(await api.recuperarSessao());
    }
    // Com o refresh guardado, a sessão continua: o cliente renova o acesso quando expira.
    if (await sessao.tokenRefresh() == null) return null;
    return Utilizador.doToken(await sessao.tokenAcesso());
  }

  void entrou(Utilizador utilizador) => _mudar(utilizador);

  void terminada() => _mudar(null);

  /// Os providers com dados do utilizador dependem do id ([DadosDaSessao.exigirSessao]);
  /// os que estão em cache sem ecrã saem também da memória (MASVS-STORAGE).
  void _mudar(Utilizador? utilizador) {
    final antes = state.value?.id;
    state = AsyncData(utilizador);
    if (antes != utilizador?.id) ref.read(avisoDeSessaoProvider).mudou();
  }

  Future<void> sair() async {
    try {
      await ref.read(autenticacaoProvider).sair();
    } on Object {
      // Sem rede: os tokens locais já foram apagados; o servidor expira-os sozinho.
    }
    _mudar(null);
  }
}
