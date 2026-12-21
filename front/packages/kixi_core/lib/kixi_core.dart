/// Cliente da API Kixi, sessão e modelos partilhados pelas 3 apps.
///
/// Os modelos e o cliente serão gerados a partir do OpenAPI do backend
/// (`/openapi.json`) assim que os endpoints estabilizarem; até lá são escritos à mão.
library;

export 'src/administracao/administracao.dart';
export 'src/api/cliente_api.dart';
export 'src/api/nova_tentativa.dart';
export 'src/api/problema_api.dart';
export 'src/auditoria/auditoria.dart';
export 'src/auth/autenticacao.dart';
export 'src/auth/contrato_sessao_web.dart';
export 'src/auth/dados_da_sessao.dart';
export 'src/auth/primeiro_arranque.dart';
export 'src/auth/sessao.dart';
export 'src/auth/textos_erro.dart';
export 'src/banco/candidaturas_banco.dart';
export 'src/carteira/carteira.dart';
export 'src/config.dart';
export 'src/ficheiros/guardar_ficheiro.dart';
export 'src/liquidacao/liquidacao.dart';
export 'src/mercado/mercado.dart';
export 'src/modelos/papel.dart';
export 'src/notificacoes/notificacoes.dart';
export 'src/onboarding/validacao.dart';
export 'src/providers.dart';
export 'src/relatorios/relatorios.dart';
