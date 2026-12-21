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
    'motivo_obrigatorio' => 'Indique o motivo.',
    'salario_fora_do_limite' =>
      'O salário indicado está acima do limite. Confirme o valor (em Kz).',
    'nao_e_a_mais_recente' =>
      'Há uma validação mais recente para este cliente.',
    'fora_da_capacidade' =>
      erro.detalhe ?? 'Esta kixikila excede a capacidade.',
    'taxa_anual_em_atraso' =>
      'Tens a taxa anual por pagar: não podes fazer novas candidaturas até ela '
          'ser cobrada.',
    'sem_salario_validado' => 'Só te podes candidatar depois de o teu banco validar a conta e o salário.',
    'ja_candidato' => 'Já tens uma candidatura a esta kixikila.',
    'sem_vagas' => 'Esta kixikila já não tem vagas.',
    'candidaturas_fechadas' => 'Esta kixikila já não aceita candidaturas.',
    'preferencias_invalidas' => 'Escolhe pelo menos um mês.',
    'desistencia_recusada' =>
      'Já não é possível desistir: a ordem de recebimento está definida.',
    'ja_terminada' => 'Esta candidatura já não está ativa.',
    'quatro_olhos' =>
      'Quatro olhos: quem criou ou gerou não pode publicar nem aprovar. '
          'Tem de ser outra pessoa.',
    'incumprimento_reportado' =>
      'O teu banco reportou uma contribuição por pagar. Não podes fazer novas '
          'candidaturas até a situação ficar resolvida.',
    'salario_abaixo_do_minimo' =>
      'O teu salário validado está abaixo do mínimo deste nível.',
    'contribuicao_fora_da_faixa' =>
      erro.detalhe ?? 'A contribuição está fora da faixa deste nível.',
    'banco_sem_dia_salario' =>
      'O banco criador não tem o dia de salários configurado.',
    'sem_aprovacao' => 'Este lote não precisa de aprovação.',
    'nota_obrigatoria' => 'Escreva uma nota.',
    'nota_longa' => erro.detalhe ?? 'A nota é demasiado longa.',
    'ja_resolvida' => 'Esta exceção já está resolvida.',
    'ja_recusado' => 'Este lote já foi recusado.',
    'decisao_obrigatoria' =>
      'Diga se o banco recebeu ou não recebeu o ficheiro.',
    'extrato_em_falta' =>
      'Falta o extrato da conta FLG do banco de custódia com data igual ou '
          'posterior à do lote. Não se aprovam saídas sem ele.',
    'flg_nao_confere' =>
      'O extrato da conta FLG do banco de custódia não confere com o razão. Não '
          'se aprovam saídas até a diferença ser explicada.',
    'sem_banco' => 'Esta conta não tem banco associado.',
    'sem_permissao' => 'Não tem permissão para esta operação.',
    'estado_invalido' => erro.detalhe ?? 'Operação não permitida neste estado.',
    'participantes_invalidos' ||
    'datas_invalidas' ||
    'dia_invalido' ||
    'contribuicao_invalida' => erro.detalhe ?? 'Dados inválidos.',
    // Backoffice: parâmetros, operadores e bancos (RF-BKO-03, RF-BKO-07).
    'propria_conta' => 'Ninguém propõe nem aprova alterações à própria conta.',
    'exige_compliance' => 'Criar, promover ou reativar uma conta da Kixi é aprovado pelo Compliance.',
    'exige_operador' => 'Esta proposta é decidida por um Operador Kixi.',
    'proposta_pendente' => 'Já há uma proposta por decidir para isto. Decida-a ou retire-a primeiro.',
    'proposta_expirada' =>
      'A data de entrada em vigor já passou. Rejeite a proposta e faça outra.',
    'sem_alteracoes' => 'A proposta não altera nada.',
    'proponente_inativo' =>
      'Quem propôs já não é Operador Kixi ativo. Rejeite a proposta.',
    'versao_agendada_posterior' =>
      erro.detalhe ?? 'Já há uma versão aprovada para uma data posterior.',
    'parametros_invalidos' => erro.detalhe ?? 'Há valores fora dos limites.',
    'data_invalida' => erro.detalhe ?? 'A data não é válida.',
    'justificacao_obrigatoria' => 'Escreva a justificação.',
    'email_em_uso' => 'Já existe um operador com este e-mail.',
    'nome_invalido' => 'Indique o nome (2 a 120 caracteres).',
    'papel_invalido' ||
    'banco_obrigatorio' ||
    'banco_proibido' => erro.detalhe ?? 'O papel e o banco não combinam.',
    'ja_ativo' => 'Este operador já está ativo.',
    'ja_inativo' => 'Este operador já está inativo.',
    'operador_inativo' => 'O operador está inativo. Reative-o primeiro.',
    'codigo_em_uso' => 'Já existe um banco com este código.',
    'codigo_imutavel' => 'O código de um banco não muda.',
    'custodia_ocupada' =>
      erro.detalhe ?? 'Outro banco já tem a custódia da conta FLG.',
    'custodia_inativa' =>
      'Um banco inativo não pode ter a custódia da conta FLG.',
    'sem_ligacao' => 'Sem ligação à internet. Verifica a rede e tenta de novo.',
    _ => 'Ocorreu um erro. Tenta novamente.',
  };
}

/// O06 · aprovar ou recusar um lote: os erros do TOTP, dos quatro olhos e do extrato
/// explicados no contexto. [kz] formata os cêntimos (a app passa `formatarKz`).
String textoErroLote(
  Object erro, {
  String Function(int centimos)? kz,
}) => switch (erro) {
  ProblemaApi(codigo: 'flg_nao_confere')
      when kz != null &&
          erro.inteiro('saldo_final') != null &&
          erro.inteiro('saldo_razao') != null =>
    'O extrato do banco de custódia${_dataIso(erro.dados['data'])} não confere com '
        'o razão: extrato ${kz(erro.inteiro('saldo_final')!)}, razão '
        '${kz(erro.inteiro('saldo_razao')!)}. Não se aprovam saídas até a diferença '
        'ser explicada.',
  ProblemaApi(codigo: 'quatro_olhos') =>
    'Foi você que gerou este lote, por isso não o pode aprovar (quatro olhos). '
        'Peça a outro Financeiro.',
  ProblemaApi(codigo: 'codigo_invalido') =>
    'O código da aplicação autenticadora está errado ou já foi usado. Não pode ser '
        'o do início de sessão: espere pelo código seguinte.',
  ProblemaApi(codigo: 'estado_invalido') =>
    'Este lote já não está por aprovar.',
  _ => textoErro(erro),
};

/// " de 28/10/2026", a partir de "2026-10-28"; vazio se não houver data.
String _dataIso(Object? valor) {
  final partes = valor is String ? valor.split('-') : const <String>[];
  return partes.length == 3 ? ' de ${partes.reversed.join('/')}' : '';
}

/// O07 · escalar ou resolver uma exceção.
String textoErroExcecao(Object erro) => switch (erro) {
  ProblemaApi(codigo: 'quatro_olhos') =>
    'Foi você que abriu ou escalou esta exceção: tem de ser outro Financeiro a '
        'resolvê-la (quatro olhos).',
  ProblemaApi(codigo: 'estado_invalido') => 'Só se escala uma exceção aberta.',
  _ => textoErro(erro),
};
