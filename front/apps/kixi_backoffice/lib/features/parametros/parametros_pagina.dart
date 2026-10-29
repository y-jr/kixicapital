import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class ParametrosPagina extends StatelessWidget {
  const ParametrosPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Parâmetros',
      requisitos: ['RF-BKO-03'],
    );
  }
}
