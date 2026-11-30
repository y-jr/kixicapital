import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'ordens_pagina.dart';

final mandatoProvider = FutureProvider.autoDispose.family<Mandato, String>(
  (ref, id) => ref.watch(mercadoProvider).mandato(id),
);

/// "Dia 25 · dez 2026 a mai 2027" (ecrã 14).
String periodoDosDebitos(Mandato m) {
  String mes(DateTime d) => formatarMesAno(d, curto: true).toLowerCase();
  return 'Dia ${m.diaLiquidacao} · ${mes(m.primeiroDebito)} a ${mes(m.ultimoDebito)}';
}

/// Mockup 14 · Mandato de débito (RF-CAN-07). Guarda-se a data e a versão do texto aceite.
class MandatoPagina extends ConsumerStatefulWidget {
  const MandatoPagina({super.key, required this.id});

  final String id;

  @override
  ConsumerState<MandatoPagina> createState() => _MandatoPaginaState();
}

class _MandatoPaginaState extends ConsumerState<MandatoPagina> {
  bool _autorizo = false;
  bool _aEnviar = false;
  String? _erro;

  Future<void> _assinar(Mandato m) async {
    setState(() {
      _aEnviar = true;
      _erro = null;
    });
    try {
      await ref
          .read(mercadoProvider)
          .assinarMandato(m.candidaturaId, m.versaoTexto);
      ref
        ..invalidate(minhasParticipacoesProvider)
        ..invalidate(mandatoProvider(widget.id));
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(const SnackBar(content: Text('Mandato assinado.')));
        context.go('/participacao/${widget.id}/calendario');
      }
    } on Object catch (e) {
      if (mounted) setState(() => _erro = textoErro(e));
    } finally {
      if (mounted) setState(() => _aEnviar = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final mandato = ref.watch(mandatoProvider(widget.id));
    return Scaffold(
      appBar: AppBar(
        leading: IconButton(
          tooltip: 'Voltar',
          icon: const Icon(Icons.arrow_back),
          onPressed: () => context.go('/ordens'),
        ),
        title: const Text('Mandato de débito'),
      ),
      body: mandato.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => Padding(
          padding: const EdgeInsets.all(20),
          child: KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
        ),
        data: _conteudo,
      ),
    );
  }

  Widget _conteudo(Mandato m) {
    final tema = Theme.of(context);
    final escolha = m.escolha == null
        ? 'nenhuma das tuas escolhas estava livre'
        : 'a tua ${m.escolha}.ª escolha';
    final assinado = m.aceiteEm != null;
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 480),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Expanded(
              child: ListView(
                padding: const EdgeInsets.all(20),
                children: [
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: const BoxDecoration(
                      color: KixiCores.verde25,
                      borderRadius: BorderRadius.all(Radius.circular(12)),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Icon(
                          Icons.check_circle_outline,
                          size: 18,
                          color: KixiCores.verde700,
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Text(
                            'O ${m.banco} aprovou a tua candidatura. O sorteio '
                            'colocou-te na posição ${m.posicao} ($escolha).',
                            style: const TextStyle(
                              color: KixiCores.verde700,
                              height: 1.4,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 14),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Text(
                            'Autorizas o débito mensal',
                            style: tema.textTheme.titleMedium,
                          ),
                          const SizedBox(height: 6),
                          _Linha(
                            'Kixikila',
                            '${m.referencia} · ${m.bancoCriador}',
                          ),
                          _Linha(
                            'Valor de cada débito',
                            formatarKz(m.contribuicaoMensal),
                          ),
                          _Linha(
                            'Conta',
                            '${m.banco} ${m.contaMascarada ?? ''}'.trim(),
                          ),
                          _Linha('Datas', periodoDosDebitos(m)),
                          _Linha(
                            'Total de débitos',
                            '${m.debitos} · ${formatarKz(m.total)}',
                          ),
                          Text(
                            'Quando o dia calha num fim de semana ou feriado, passa '
                            'para o dia útil seguinte.',
                            style: TextStyle(
                              fontSize: 12.5,
                              color: tema.colorScheme.onSurfaceVariant,
                            ),
                          ),
                          const Divider(height: 24),
                          Row(
                            children: [
                              Expanded(
                                child: Text(
                                  'Recebes a ${formatarData(m.recebeEm)}',
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                              ),
                              Text(
                                formatarKz(m.recebes),
                                style: const TextStyle(
                                  fontSize: 18,
                                  fontWeight: FontWeight.w800,
                                  color: KixiCores.verde700,
                                ),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(height: 10),
                  if (assinado)
                    KixiCaixa(
                      texto:
                          'Assinaste o mandato a ${formatarData(m.aceiteEm!.toLocal())}.',
                    )
                  else
                    CheckboxListTile(
                      value: _autorizo,
                      onChanged: (v) => setState(() => _autorizo = v ?? false),
                      controlAffinity: ListTileControlAffinity.leading,
                      contentPadding: EdgeInsets.zero,
                      title: Text(
                        'Li e autorizo o ${m.banco} a debitar as contribuições nas '
                        'datas indicadas.',
                      ),
                    ),
                  const SizedBox(height: 10),
                  // O mockup diz "depois de assinares, a ordem fica fixa", mas a ordem
                  // já é fixa desde o sorteio (RF-ORD-03, TC-20).
                  const KixiCaixa(
                    tipo: KixiCaixaTipo.aviso,
                    texto:
                        'A ordem já está fixa. Se uma contribuição falhar, o '
                        'pagamento do grupo nesse mês é suspenso.',
                  ),
                  if (_erro != null) ...[
                    const SizedBox(height: 10),
                    KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
                  ],
                ],
              ),
            ),
            if (!assinado)
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 8, 20, 20),
                child: FilledButton(
                  onPressed: _autorizo && !_aEnviar ? () => _assinar(m) : null,
                  child: Text(_aEnviar ? 'A assinar…' : 'Assinar mandato'),
                ),
              ),
          ],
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
    padding: const EdgeInsets.symmetric(vertical: 6),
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
