import '../api/problema_api.dart';

/// Mensagens para o utilizador, por código de erro da API. Nunca mostram o `detail`
/// técnico nem dizem se uma conta existe.
String textoErro(Object erro) {
  if (erro is! ProblemaApi) {
    return 'Ocorreu um erro inesperado. Tenta novamente.';
  }
  final minutos = erro.repetirEm == null
      ? null
      : (erro.repetirEm!.inSeconds / 60).ceil();
  return switch (erro.codigo) {
    'credenciais_invalidas' => 'Os dados de acesso não estão certos.',
    'conta_bloqueada' =>
      'Conta bloqueada por tentativas erradas. '
          'Tenta de novo ${minutos == null ? 'mais tarde' : 'daqui a $minutos min'}.',
    'codigo_invalido' => 'Código errado ou expirado.',
    'reenvio_cedo' => 'Aguarda um pouco antes de pedir outro código.',
    'demasiados_pedidos' =>
      'Demasiadas tentativas. Tenta de novo '
          '${minutos == null ? 'mais tarde' : 'daqui a $minutos min'}.',
    'ligacao_invalida' => 'A ligação é inválida ou já expirou.',
    'sessao_invalida' => 'A sessão terminou. Entra de novo.',
    'telefone_invalido' => 'Indica um número de telemóvel angolano.',
    'bi_invalido' => 'O número do BI não é válido.',
    'conta_invalida' => 'O número de conta não é válido.',
    'idade_minima' => erro.detalhe ?? 'Não tens a idade mínima.',
    'palavra_passe_fraca' => erro.detalhe ?? 'A palavra-passe é fraca.',
    'consentimento_obrigatorio' =>
      'É preciso aceitar a partilha de dados e o débito autorizado.',
    'banco_invalido' => 'Escolhe um banco da lista.',
    'dados_invalidos' => 'Há campos por corrigir.',
    'conflito' => 'Não foi possível concluir. Tenta novamente.',
    'sem_ligacao' => 'Sem ligação à internet. Verifica a rede e tenta de novo.',
    _ => 'Ocorreu um erro. Tenta novamente.',
  };
}
