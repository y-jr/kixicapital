import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class ValidacoesPagina extends StatelessWidget {
  const ValidacoesPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Validações',
      requisitos: ['RF-ONB-02', 'RF-ONB-03', 'RF-BKO-01'],
    );
  }
}
