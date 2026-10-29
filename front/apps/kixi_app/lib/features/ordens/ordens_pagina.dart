import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class OrdensPagina extends StatelessWidget {
  const OrdensPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Ordens',
      requisitos: ['RF-CAR-03', 'RF-CAN-06', 'RF-CAN-07'],
    );
  }
}
