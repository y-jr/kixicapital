import 'package:flutter/material.dart';

/// Marcador para ecrãs ainda não implementados: mostra os requisitos que o ecrã cobre.
class KixiPaginaPorConstruir extends StatelessWidget {
  const KixiPaginaPorConstruir({
    super.key,
    required this.titulo,
    required this.requisitos,
  });

  final String titulo;
  final List<String> requisitos;

  @override
  Widget build(BuildContext context) {
    final texto = Theme.of(context).textTheme;
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 480),
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                titulo,
                style: texto.headlineSmall,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 12),
              Text('Por implementar', style: texto.bodyMedium),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                alignment: WrapAlignment.center,
                children: [for (final r in requisitos) Chip(label: Text(r))],
              ),
            ],
          ),
        ),
      ),
    );
  }
}
