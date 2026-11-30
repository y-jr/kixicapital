import 'package:flutter/widgets.dart';
import 'package:flutter_svg/flutter_svg.dart';

enum KixiLogoVariante {
  /// Sobre fundos claros.
  cor('kixi-logo.svg'),

  /// Sobre fundos marinho (ecrã de boas-vindas, painel do B01).
  negativo('kixi-logo-negativo.svg');

  const KixiLogoVariante(this.ficheiro);

  final String ficheiro;
}

/// O logótipo oficial, de docs/identidade/logos (regra 11): nunca recriado com texto.
class KixiLogo extends StatelessWidget {
  const KixiLogo({
    super.key,
    this.variante = KixiLogoVariante.cor,
    this.altura = 32,
  });

  final KixiLogoVariante variante;
  final double altura;

  @override
  Widget build(BuildContext context) => SvgPicture.asset(
    'assets/logos/${variante.ficheiro}',
    package: 'kixi_ui',
    height: altura,
    semanticsLabel: 'Kixi Capital',
  );
}
