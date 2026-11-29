import 'package:flutter/material.dart';

/// Indicador de passos do registo (mockups 04 e 05: "1 de 2").
class KixiPassos extends StatelessWidget {
  const KixiPassos({super.key, required this.atual, required this.total});

  final int atual;
  final int total;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    return Semantics(
      label: 'Passo $atual de $total',
      child: Row(
        children: [
          for (var i = 1; i <= total; i++) ...[
            if (i > 1) const SizedBox(width: 6),
            Expanded(
              child: Container(
                height: 4,
                decoration: BoxDecoration(
                  color: i <= atual ? esquema.primary : esquema.outlineVariant,
                  borderRadius: const BorderRadius.all(Radius.circular(2)),
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}
