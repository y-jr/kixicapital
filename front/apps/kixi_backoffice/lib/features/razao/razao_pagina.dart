import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class RazaoPagina extends StatelessWidget {
  const RazaoPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Razão',
      requisitos: ['RF-RAZ-04', 'RF-RAZ-05'],
    );
  }
}
