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
    'nao_encontrado' => 'Não encontrado.',
    'ja_decidida' => 'Este pedido já foi decidido.',
    'prazo_esgotado' => 'O prazo de análise terminou e a candidatura expirou.',
    'validacao_caducada' =>
      'A validação do cliente já não está em vigor: só é possível rejeitar.',
    'mensagem_obrigatoria' => 'Escreva a mensagem para o cliente.',
    'mandato_indisponivel' =>
      'O mandato só se assina depois de sorteada a ordem.',
    'versao_desatualizada' =>
      'O texto do mandato mudou. Volta a abrir o mandato e lê-o outra vez.',
    'sem_ordem' => 'Esta kixikila ainda não tem ordem.',
    'mensagem_com_dados' =>
      'A mensagem não pode ter números de documentos, contas ou telefones, '
          'e-mails nem ligações.',
    'mensagem_longa' => 'A mensagem tem no máximo 500 caracteres.',
    'prazo_mandato_esgotado' => 'O prazo para assinar o mandato terminou.',
    'ja_assinado' => 'O mandato já foi assinado.',
    'ja_pendente' => 'Este cliente já tem uma validação em curso.',
    'salario_obrigatorio' => 'Indique o salário mensal líquido.',
    'verificacoes_incompletas' =>
      'Para aprovar, confirme a titularidade da conta e a situação de crédito.',
    'motivo_obrigatorio' => 'Indique o motivo da rejeição.',
    'salario_fora_do_limite' =>
      'O salário indicado está acima do limite. Confirme o valor (em Kz).',
    'nao_e_a_mais_recente' =>
      'Há uma validação mais recente para este cliente.',
    'fora_da_capacidade' =>
      erro.detalhe ?? 'Esta kixikila excede a capacidade.',
    'sem_salario_validado' => 'Só te podes candidatar depois de o teu banco validar a conta e o salário.',
    'ja_candidato' => 'Já tens uma candidatura a esta kixikila.',
    'sem_vagas' => 'Esta kixikila já não tem vagas.',
    'candidaturas_fechadas' => 'Esta kixikila já não aceita candidaturas.',
    'preferencias_invalidas' => 'Escolhe pelo menos um mês.',
    'desistencia_recusada' =>
      'Já não é possível desistir: a ordem de recebimento está definida.',
    'ja_terminada' => 'Esta candidatura já não está ativa.',
    'quatro_olhos' =>
      'A publicação tem de ser feita por outro operador (quatro olhos).',
    'estado_invalido' => erro.detalhe ?? 'Operação não permitida neste estado.',
    'participantes_invalidos' ||
    'datas_invalidas' ||
    'dia_invalido' ||
    'contribuicao_invalida' => erro.detalhe ?? 'Dados inválidos.',
    'sem_ligacao' => 'Sem ligação à internet. Verifica a rede e tenta de novo.',
    _ => 'Ocorreu um erro. Tenta novamente.',
  };
}
