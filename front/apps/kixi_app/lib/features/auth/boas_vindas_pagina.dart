import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Mockup 01 · Boas-vindas.
class BoasVindasPagina extends StatelessWidget {
  const BoasVindasPagina({super.key});

  @override
  Widget build(BuildContext context) {
    final texto = Theme.of(context).textTheme;
    return Scaffold(
      body: KixiFundoMarca(
        child: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Padding(
                padding: const EdgeInsets.fromLTRB(24, 22, 24, 20),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Expanded(
                      child: ListView(
                        children: [
                          const Align(
                            alignment: Alignment.centerLeft,
                            child: KixiLogo(
                              variante: KixiLogoVariante.negativo,
                              altura: 34,
                            ),
                          ),
                          const SizedBox(height: 40),
                          const _Pilula(),
                          const SizedBox(height: 18),
                          Text.rich(
                            const TextSpan(
                              text: 'A kixikila de sempre, ',
                              children: [
                                TextSpan(
                                  text: 'agora validada pelo teu banco.',
                                  style: TextStyle(color: KixiCores.menta400),
                                ),
                              ],
                            ),
                            style: texto.displaySmall?.copyWith(
                              color: Colors.white,
                              fontSize: 34,
                              height: 1.15,
                            ),
                          ),
                          const SizedBox(height: 18),
                          const Text(
                            'Poupa em grupo, com débito automático e a cabeça paga '
                            'na data combinada.',
                            style: TextStyle(fontSize: 16, color: Colors.white),
                          ),
                          const SizedBox(height: 22),
                          const _Vantagem(
                            icone: Icons.verified_user_outlined,
                            texto:
                                'Cada participante é validado pelo seu banco',
                          ),
                          const _Vantagem(
                            icone: Icons.calendar_month_outlined,
                            texto: 'Calendário fixo de contribuições e recebimentos',
                          ),
                          const _Vantagem(
                            icone: Icons.groups_outlined,
                            texto: 'Grupos de até 6 pessoas, sem juros',
                          ),
                        ],
                      ),
                    ),
                    FilledButton(
                      style: FilledButton.styleFrom(
                        backgroundColor: KixiCores.menta400,
                        foregroundColor: KixiCores.marinho950,
                      ),
                      onPressed: () => context.push('/registo'),
                      child: const Text('Abrir conta'),
                    ),
                    const SizedBox(height: 12),
                    OutlinedButton(
                      style: OutlinedButton.styleFrom(
                        foregroundColor: Colors.white,
                        side: const BorderSide(color: Colors.white, width: 1.5),
                      ),
                      onPressed: () => context.push('/entrar'),
                      child: const Text('Já tenho conta'),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _Pilula extends StatelessWidget {
  const _Pilula();

  @override
  Widget build(BuildContext context) => Align(
    alignment: Alignment.centerLeft,
    child: Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.12),
        borderRadius: const BorderRadius.all(Radius.circular(999)),
        border: Border.all(color: Colors.white.withValues(alpha: 0.25)),
      ),
      child: const Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(Icons.auto_awesome, size: 14),
          SizedBox(width: 6),
          Flexible(
            child: Text(
              'Kixikila digital · Validada pelos bancos',
              style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
            ),
          ),
        ],
      ),
    ),
  );
}

class _Vantagem extends StatelessWidget {
  const _Vantagem({required this.icone, required this.texto});

  final IconData icone;
  final String texto;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: Row(
      children: [
        Container(
          width: 40,
          height: 40,
          decoration: BoxDecoration(
            color: Colors.white.withValues(alpha: 0.12),
            borderRadius: const BorderRadius.all(Radius.circular(12)),
          ),
          child: Icon(icone, size: 20),
        ),
        const SizedBox(width: 14),
        Expanded(child: Text(texto, style: const TextStyle(fontSize: 15))),
      ],
    ),
  );
}
