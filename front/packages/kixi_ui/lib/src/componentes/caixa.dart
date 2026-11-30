import 'package:flutter/material.dart';

import '../tema.dart';

enum KixiCaixaTipo { info, aviso, erro }

/// Caixas de informação, aviso e erro dos mockups (`caixa-info`, `caixa-aviso`). O erro é
/// anunciado aos leitores de ecrã (RNF-17), não só mostrado a vermelho.
class KixiCaixa extends StatelessWidget {
  const KixiCaixa({
    super.key,
    required this.texto,
    this.tipo = KixiCaixaTipo.info,
  });

  final String texto;
  final KixiCaixaTipo tipo;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final (fundo, frente, icone) = switch (tipo) {
      KixiCaixaTipo.info => (
        esquema.tertiaryContainer,
        esquema.onTertiaryContainer,
        Icons.shield_outlined,
      ),
      KixiCaixaTipo.aviso => (
        KixiCores.avisoClaro,
        KixiCores.aviso,
        Icons.info_outline,
      ),
      KixiCaixaTipo.erro => (
        esquema.errorContainer,
        esquema.onErrorContainer,
        Icons.error_outline,
      ),
    };
    return Semantics(
      liveRegion: tipo == KixiCaixaTipo.erro,
      container: true,
      child: Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: fundo,
          borderRadius: const BorderRadius.all(Radius.circular(12)),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icone, size: 18, color: frente),
            const SizedBox(width: 10),
            Expanded(
              child: Text(texto, style: TextStyle(color: frente, height: 1.4)),
            ),
          ],
        ),
      ),
    );
  }
}
