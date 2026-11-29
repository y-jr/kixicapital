import 'package:flutter/material.dart';

import '../tema.dart';

/// Fundo marinho da marca (mockup 01 e painel do B01): gradiente `hero` da identidade.
/// O texto por cima usa branco e menta, que têm contraste AA sobre todo o gradiente.
class KixiFundoMarca extends StatelessWidget {
  const KixiFundoMarca({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) => DecoratedBox(
    decoration: const BoxDecoration(gradient: KixiGradientes.hero),
    child: DefaultTextStyle.merge(
      style: const TextStyle(color: Colors.white),
      child: IconTheme.merge(
        data: const IconThemeData(color: KixiCores.menta400),
        child: child,
      ),
    ),
  );
}
