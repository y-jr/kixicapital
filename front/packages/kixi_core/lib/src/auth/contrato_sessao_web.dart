/// Contrato da sessão na web com o backend (pós-S6): o refresh token vive num cookie
/// `__Host-kixi_refresh` (`HttpOnly; Secure; SameSite=Strict; Path=/`, sem `Domain`) que o
/// JavaScript não lê. O prefixo `__Host-` prende-o à origem exata da API, que na web em
/// release é a própria origem da app (`KixiConfig.resolverApiUrl`): as 3 apps não o
/// partilham. Em dev, com o modo inseguro do backend (HTTP), chama-se [nomeCookieDev].
///
/// Fica isolado aqui para se ajustar num só sítio se o backend divergir.
/// - Todos os pedidos a `/auth/*` levam [cabecalhoCliente]: [clienteWeb] e vão com
///   credenciais (cookies), também entre portas de localhost em dev (mesmo site).
/// - As respostas que emitem sessão não trazem `refresh_token` no JSON (null ou ausente):
///   o servidor põe o cookie [nomeCookie].
/// - `/auth/refresh` e `/auth/sair` vão com o corpo vazio: o servidor lê o cookie.
abstract final class ContratoSessaoWeb {
  static const cabecalhoCliente = 'X-Kixi-Cliente';
  static const clienteWeb = 'web';

  /// Só documental: a app nunca o lê nem o escreve (é `HttpOnly`).
  static const nomeCookie = '__Host-kixi_refresh';

  /// Em dev (backend em modo inseguro, sem HTTPS), onde `__Host-` não é aceite.
  static const nomeCookieDev = 'kixi_refresh';

  /// Opção do adaptador web do Dio (`XMLHttpRequest.withCredentials`) por pedido. Só se
  /// liga nos pedidos a [prefixoAuth]: apesar de o cookie ter `Path=/`, os outros pedidos
  /// não precisam dele.
  static const extraComCredenciais = 'withCredentials';

  /// Prefixo dos caminhos de autenticação (relativo a `/api/v1`).
  static const prefixoAuth = '/auth/';
}
