import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class CarteiraPagina extends StatelessWidget {
  const CarteiraPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Carteira',
      requisitos: ['RF-CAR-01', 'RF-CAR-02'],
    );
  }
}
