import 'package:flutter/material.dart';

/// Uma barra do [KixiGraficoBarras].
class KixiBarra {
  const KixiBarra({
    required this.rotulo,
    required this.valor,
    required this.texto,
  });

  /// Por baixo da barra (ex.: "Out").
  final String rotulo;

  /// A altura relativa; nunca dinheiro em `double` (é só o tamanho da barra).
  final int valor;

  /// Por cima da barra e para os leitores de ecrã (ex.: "21,6").
  final String texto;
}

/// Gráfico de barras simples (O01 · "Cabeças pagas por mês"), sem dependências e só com as
/// cores do tema. A última barra fica em destaque (o mês atual). Cada barra é anunciada aos
/// leitores de ecrã com o rótulo e o texto (RNF-17).
class KixiGraficoBarras extends StatelessWidget {
  const KixiGraficoBarras({
    super.key,
    required this.barras,
    this.altura = 160,
    this.destacarUltima = true,
  });

  final List<KixiBarra> barras;
  final double altura;
  final bool destacarUltima;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final maximo = barras.fold(0, (m, b) => b.valor > m ? b.valor : m);
    return SizedBox(
      height: altura + 48,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          for (final (i, b) in barras.indexed)
            Expanded(
              child: Semantics(
                label: '${b.rotulo}: ${b.texto}',
                excludeSemantics: true,
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 6),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.end,
                    children: [
                      Text(
                        b.texto,
                        style: TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          color: destacarUltima && i == barras.length - 1
                              ? esquema.primary
                              : esquema.onSurface,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Container(
                        height: maximo == 0
                            ? 2
                            : 2 + (altura - 2) * b.valor / maximo,
                        decoration: BoxDecoration(
                          color: destacarUltima && i == barras.length - 1
                              ? esquema.primary
                              : esquema.primaryContainer,
                          borderRadius: const BorderRadius.vertical(
                            top: Radius.circular(6),
                          ),
                        ),
                      ),
                      const SizedBox(height: 6),
                      Text(
                        b.rotulo,
                        style: TextStyle(
                          fontSize: 12,
                          color: esquema.onSurfaceVariant,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}
