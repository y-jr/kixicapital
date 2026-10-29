import 'package:flutter/material.dart';

/// Estado de kixikila, candidatura, lote ou exceção, com cor consistente nas 3 apps.
class KixiEstadoChip extends StatelessWidget {
  const KixiEstadoChip(this.estado, {super.key});

  final String estado;

  static const _rotulos = {
    'rascunho': 'Rascunho',
    'publicada': 'Publicada',
    'completa': 'Completa',
    'ordem_definida': 'Ordem definida',
    'ativa': 'Ativa',
    'suspensa': 'Suspensa',
    'concluida': 'Concluída',
    'cancelada': 'Cancelada',
    'submetida': 'Submetida',
    'em_analise': 'Em análise',
    'aprovada': 'Aprovada',
    'rejeitada': 'Rejeitada',
    'expirada': 'Expirada',
    'mandato_aceite': 'Mandato aceite',
  };

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final (fundo, texto) = switch (estado) {
      'ativa' ||
      'aprovada' ||
      'concluida' => (esquema.secondaryContainer, esquema.onSecondaryContainer),
      'suspensa' ||
      'rejeitada' ||
      'cancelada' ||
      'expirada' => (esquema.errorContainer, esquema.onErrorContainer),
      _ => (esquema.surfaceContainerHighest, esquema.onSurfaceVariant),
    };
    return Chip(
      label: Text(_rotulos[estado] ?? estado, style: TextStyle(color: texto)),
      backgroundColor: fundo,
      side: BorderSide.none,
      visualDensity: VisualDensity.compact,
    );
  }
}
