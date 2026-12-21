import 'package:flutter/material.dart';

import '../tema.dart';

/// Estado de kixikila, candidatura, ciclo, contribuição, lote, instrução ou exceção, com
/// cor consistente nas 3 apps. As cores vêm só do tema (regra 11) e têm contraste AA.
class KixiEstadoChip extends StatelessWidget {
  const KixiEstadoChip(this.estado, {super.key});

  final String estado;

  static const rotulos = {
    // candidatura e participação
    'pendente': 'Pendente',
    'submetida': 'Submetida',
    'em_analise': 'Em análise',
    'aprovada': 'Aprovada',
    'rejeitada': 'Rejeitada',
    'expirada': 'Expirada',
    'mandato_aceite': 'Mandato aceite',
    'desistencia': 'Desistência',
    'por_assinar': 'Por assinar',
    'aceite': 'Aceite',
    // kixikila
    'rascunho': 'Rascunho',
    'publicada': 'Publicada',
    'completa': 'Completa',
    'ordem_definida': 'Ordem definida',
    'ativa': 'Ativa',
    'suspensa': 'Suspensa',
    'concluida': 'Concluída',
    'cancelada': 'Cancelada',
    // ciclo
    'agendado': 'Agendado',
    'em_cobranca': 'Em cobrança',
    'reconciliado': 'Reconciliado',
    'suspenso': 'Suspenso',
    'pago': 'Pago',
    'fechado': 'Fechado',
    'cancelado': 'Cancelado',
    // contribuição
    'por_gerar': 'Por gerar',
    'creditada': 'Creditada',
    'falha': 'Falha',
    // lote
    'gerado': 'Por aprovar',
    'aprovado': 'Aprovado',
    'enviado': 'Enviado',
    'envio_incerto': 'Envio incerto',
    'retorno_recebido': 'Retorno recebido',
    'concluido': 'Concluído',
    'recusado': 'Recusado',
    'rejeitado': 'Rejeitado',
    // instrução
    'enviada': 'Enviada',
    'executada': 'Executada',
    'recusada': 'Recusada',
    'revogada': 'Revogada',
    // taxa anual
    'paga': 'Paga',
    'falhou': 'Falhou',
    'em_atraso': 'Em atraso',
    // exceção
    'aberta': 'Aberta',
    'escalada': 'Escalada',
    'resolvida': 'Resolvida',
    // operador (RF-BKO-07)
    'ativo': 'Ativo',
    'convidado': 'Convidado',
    'inativo': 'Inativo',
  };

  static const _positivos = {
    'ativa',
    'aprovada',
    'aceite',
    'pago',
    'concluida',
    'reconciliado',
    'fechado',
    'creditada',
    'aprovado',
    'concluido',
    'executada',
    'resolvida',
    'paga',
    'ativo',
  };

  static const _negativos = {
    'suspensa',
    'rejeitada',
    'cancelada',
    'expirada',
    'suspenso',
    'cancelado',
    'falha',
    'recusado',
    'rejeitado',
    'recusada',
    'aberta',
    'falhou',
    'em_atraso',
  };

  static const _avisos = {
    'pendente',
    'em_analise',
    'por_assinar',
    'em_cobranca',
    'gerado',
    'escalada',
    'envio_incerto',
    'convidado',
  };

  /// O rótulo em português, ou o próprio código se for desconhecido.
  static String rotulo(String estado) => rotulos[estado] ?? estado;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final (fundo, texto) = switch (estado) {
      _ when _positivos.contains(estado) => (
        esquema.secondaryContainer,
        esquema.onSecondaryContainer,
      ),
      _ when _negativos.contains(estado) => (
        esquema.errorContainer,
        esquema.onErrorContainer,
      ),
      _ when _avisos.contains(estado) => (
        KixiCores.avisoClaro,
        KixiCores.aviso,
      ),
      _ => (esquema.surfaceContainerHighest, esquema.onSurfaceVariant),
    };
    return Chip(
      label: Text(rotulo(estado), style: TextStyle(color: texto)),
      backgroundColor: fundo,
      side: BorderSide.none,
      visualDensity: VisualDensity.compact,
    );
  }
}
