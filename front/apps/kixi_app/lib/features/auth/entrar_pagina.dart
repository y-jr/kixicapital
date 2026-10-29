import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class EntrarPagina extends StatelessWidget {
  const EntrarPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const Scaffold(
      body: KixiPaginaPorConstruir(
        titulo: 'Entrar',
        requisitos: ['RF-AUT-03', 'RF-AUT-04'],
      ),
    );
  }
}
