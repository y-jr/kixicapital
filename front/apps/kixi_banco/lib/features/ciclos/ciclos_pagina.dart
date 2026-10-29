import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class CiclosPagina extends StatelessWidget {
  const CiclosPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Ciclos',
      requisitos: ['RF-BKO-02'],
    );
  }
}
