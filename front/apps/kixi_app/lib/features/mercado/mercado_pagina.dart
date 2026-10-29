import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class MercadoPagina extends StatelessWidget {
  const MercadoPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Mercado',
      requisitos: ['RF-MKT-03', 'RF-MKT-04', 'RF-MKT-05', 'RF-CAN-01'],
    );
  }
}
