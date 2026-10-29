import 'package:flutter/material.dart';

import '../formatos.dart';

/// Indicador de carteira: "Comprometido por mês", "Total recebido"… (RF-CAR-01).
class KixiCartaoValor extends StatelessWidget {
  const KixiCartaoValor({
    super.key,
    required this.rotulo,
    required this.centimos,
    this.icone,
    this.destaque = false,
  });

  final String rotulo;
  final int centimos;
  final IconData? icone;
  final bool destaque;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final texto = Theme.of(context).textTheme;
    return Card(
      color: destaque
          ? esquema.secondaryContainer
          : esquema.surfaceContainerLow,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (icone != null) Icon(icone, color: esquema.primary),
            const SizedBox(height: 8),
            Text(formatarKz(centimos), style: texto.titleLarge),
            Text(rotulo.toUpperCase(), style: texto.labelSmall),
          ],
        ),
      ),
    );
  }
}
