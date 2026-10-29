import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class AuditoriaPagina extends StatelessWidget {
  const AuditoriaPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Auditoria',
      requisitos: ['RF-BKO-06'],
    );
  }
}
