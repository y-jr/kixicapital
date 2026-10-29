import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class ExcecoesPagina extends StatelessWidget {
  const ExcecoesPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Exceções',
      requisitos: ['RF-LIQ-05'],
    );
  }
}
