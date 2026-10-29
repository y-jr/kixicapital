import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class LotesPagina extends StatelessWidget {
  const LotesPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Lotes',
      requisitos: ['RF-LIQ-04', 'RF-BKO-04'],
    );
  }
}
