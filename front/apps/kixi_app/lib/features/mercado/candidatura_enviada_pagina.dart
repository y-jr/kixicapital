import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Mockup 10 · Candidatura enviada (RF-CAN-03, RF-CAN-04).
class CandidaturaEnviadaPagina extends StatelessWidget {
  const CandidaturaEnviadaPagina({
    super.key,
    required this.kixikila,
    required this.candidatura,
  });

  final KixikilaMercado kixikila;
  final Candidatura candidatura;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final preferencias = candidatura.preferencias
        .map(
          (p) =>
              formatarMesAno(mesDaPosicao(kixikila.dataInicio, p), curto: true),
        )
        .join(', ');
    return Scaffold(
      backgroundColor: tema.colorScheme.surface,
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 440),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(
                  child: ListView(
                    padding: const EdgeInsets.fromLTRB(24, 56, 24, 24),
                    children: [
                      Center(
                        child: CircleAvatar(
                          radius: 44,
                          backgroundColor: tema.colorScheme.primaryContainer,
                          child: Icon(
                            Icons.check,
                            size: 44,
                            color: tema.colorScheme.primary,
                          ),
                        ),
                      ),
                      const SizedBox(height: 22),
                      Semantics(
                        header: true,
                        child: Text(
                          'Candidatura enviada ao ${candidatura.banco}',
                          textAlign: TextAlign.center,
                          style: tema.textTheme.headlineSmall,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text(
                        'O teu banco tem até ${formatarData(candidatura.analiseAte)} para '
                        'responder. Reservámos a vaga e '
                        '${formatarKz(kixikila.contribuicaoMensal)} da tua capacidade.',
                        textAlign: TextAlign.center,
                        style: TextStyle(
                          color: tema.colorScheme.onSurfaceVariant,
                        ),
                      ),
                      const SizedBox(height: 22),
                      Card(
                        child: Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 16,
                            vertical: 6,
                          ),
                          child: Column(
                            children: [
                              _Linha(
                                'Kixikila',
                                '${kixikila.referencia} · ${kixikila.bancoCriador}',
                              ),
                              _Linha(
                                'Contribuição',
                                '${formatarKz(kixikila.contribuicaoMensal)}/mês',
                              ),
                              _Linha('Preferências', preferencias),
                              const _Linha('Estado', 'Em análise no banco'),
                              _Linha(
                                'Prazo de resposta',
                                formatarData(candidatura.analiseAte),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.fromLTRB(24, 8, 24, 20),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      FilledButton(
                        onPressed: () => context.go('/ordens'),
                        child: const Text('Ver as minhas ordens'),
                      ),
                      const SizedBox(height: 8),
                      TextButton(
                        onPressed: () => context.go('/mercado'),
                        child: const Text('Voltar ao mercado'),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _Linha extends StatelessWidget {
  const _Linha(this.rotulo, this.valor);

  final String rotulo;
  final String valor;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 10),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Expanded(
          child: Text(
            rotulo,
            style: TextStyle(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
        ),
        Flexible(
          child: Text(
            valor,
            textAlign: TextAlign.right,
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
        ),
      ],
    ),
  );
}
