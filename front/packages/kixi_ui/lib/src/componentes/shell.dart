import 'package:flutter/material.dart';

class KixiDestino {
  const KixiDestino({
    required this.caminho,
    required this.rotulo,
    required this.icone,
  });

  final String caminho;
  final String rotulo;
  final IconData icone;
}

/// Estrutura de navegação comum: barra inferior em ecrãs estreitos (telemóvel),
/// rail lateral em ecrãs largos (web). Usada pelas 3 apps.
class KixiShell extends StatelessWidget {
  const KixiShell({
    super.key,
    required this.titulo,
    required this.destinos,
    required this.caminhoAtual,
    required this.aoNavegar,
    required this.child,
    this.acoes = const [],
  });

  final String titulo;
  final List<KixiDestino> destinos;
  final String caminhoAtual;
  final ValueChanged<String> aoNavegar;
  final Widget child;
  final List<Widget> acoes;

  int get _indice {
    final i = destinos.indexWhere((d) => caminhoAtual.startsWith(d.caminho));
    return i < 0 ? 0 : i;
  }

  @override
  Widget build(BuildContext context) {
    final largo = MediaQuery.sizeOf(context).width >= 720;
    final barra = AppBar(title: Text(titulo), actions: acoes);
    if (!largo) {
      return Scaffold(
        appBar: barra,
        body: child,
        bottomNavigationBar: NavigationBar(
          selectedIndex: _indice,
          onDestinationSelected: (i) => aoNavegar(destinos[i].caminho),
          destinations: [
            for (final d in destinos)
              NavigationDestination(icon: Icon(d.icone), label: d.rotulo),
          ],
        ),
      );
    }
    return Scaffold(
      appBar: barra,
      body: Row(
        children: [
          NavigationRail(
            selectedIndex: _indice,
            labelType: NavigationRailLabelType.all,
            onDestinationSelected: (i) => aoNavegar(destinos[i].caminho),
            destinations: [
              for (final d in destinos)
                NavigationRailDestination(
                  icon: Icon(d.icone),
                  label: Text(d.rotulo),
                ),
            ],
          ),
          const VerticalDivider(width: 1),
          Expanded(child: child),
        ],
      ),
    );
  }
}
