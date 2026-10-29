import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class KixikilasPagina extends StatelessWidget {
  const KixikilasPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Kixikilas',
      requisitos: ['RF-MKT-01', 'RF-MKT-02', 'RF-MKT-06', 'RF-ORD-04'],
    );
  }
}
