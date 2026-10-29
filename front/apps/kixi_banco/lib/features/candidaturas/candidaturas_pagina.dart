import 'package:flutter/material.dart';
import 'package:kixi_ui/kixi_ui.dart';

class CandidaturasPagina extends StatelessWidget {
  const CandidaturasPagina({super.key});

  @override
  Widget build(BuildContext context) {
    return const KixiPaginaPorConstruir(
      titulo: 'Candidaturas',
      requisitos: ['RF-CAN-04', 'RF-BKO-01'],
    );
  }
}
