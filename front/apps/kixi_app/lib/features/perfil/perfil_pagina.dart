import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class PerfilPagina extends StatelessWidget {
  const PerfilPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Perfil',
      requisitos: ['RF-ONB-05', 'RF-NOT-03', 'RF-AUT-07'],
    );
  }
}
