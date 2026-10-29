import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class RegistoPagina extends StatelessWidget {
  const RegistoPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const Scaffold(
      body: KixiPaginaPorConstruir(
        titulo: 'Abrir conta',
        requisitos: ['RF-AUT-01', 'RF-AUT-02', 'RF-AUT-06'],
      ),
    );
  }
}
