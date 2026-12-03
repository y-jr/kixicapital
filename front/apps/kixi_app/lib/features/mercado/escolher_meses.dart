import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'kixikila_pagina.dart';
import 'mercado_pagina.dart';

/// Mockup 09 · Escolher meses de recebimento (regra 6.4.1): por ordem de preferência.
Future<void> escolherMeses(
  BuildContext context,
  WidgetRef ref,
  KixikilaMercado k,
) => showModalBottomSheet<void>(
  context: context,
  isScrollControlled: true,
  showDragHandle: true,
  builder: (_) => _EscolherMeses(k: k),
);

class _EscolherMeses extends ConsumerStatefulWidget {
  const _EscolherMeses({required this.k});

  final KixikilaMercado k;

  @override
  ConsumerState<_EscolherMeses> createState() => _EscolherMesesState();
}

class _EscolherMesesState extends ConsumerState<_EscolherMeses> {
  final _escolhas = <int>[];

  /// A mesma chave enquanto a folha está aberta: repetir depois de uma falha de rede
  /// não cria outra candidatura (RNF-11).
  final _chave = ClienteApi.novaChaveIdempotencia();
  bool _aCarregar = false;
  String? _erro;

  void _alternar(int posicao) => setState(() {
    if (!_escolhas.remove(posicao)) _escolhas.add(posicao);
  });

  Future<void> _submeter() async {
    setState(() {
      _aCarregar = true;
      _erro = null;
    });
    final k = widget.k;
    try {
      final candidatura = await ref
          .read(mercadoProvider)
          .candidatar(k.id, List.of(_escolhas), chave: _chave);
      ref
        ..invalidate(mercadoListaProvider)
        ..invalidate(capacidadeProvider)
        ..invalidate(kixikilaProvider(k.id));
      if (!mounted) return;
      Navigator.of(context).pop();
      GoRouter.of(context)
          .push('/kixikila/${k.id}/enviada', extra: (k, candidatura));
    } on ProblemaApi catch (e) {
      if (e.codigo == 'fora_da_capacidade' && mounted) {
        Navigator.of(context).pop();
        await mostrarExcedeCapacidade(context, k, e);
        return;
      }
      setState(() => _erro = textoErro(e));
    } on Object catch (e) {
      setState(() => _erro = textoErro(e));
    } finally {
      if (mounted) setState(() => _aCarregar = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final k = widget.k;
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 0, 20, 16),
        child: ConstrainedBox(
          constraints: BoxConstraints(
            maxHeight: MediaQuery.sizeOf(context).height * 0.85,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                'Em que meses preferes receber?',
                style: tema.textTheme.titleLarge?.copyWith(fontSize: 20),
              ),
              const SizedBox(height: 6),
              Text(
                'Escolhe por ordem de preferência. Se várias pessoas quiserem o mesmo '
                'mês, decide um sorteio auditável.',
                style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
              ),
              const SizedBox(height: 14),
              Flexible(
                child: ListView(
                  shrinkWrap: true,
                  children: [
                    for (var posicao = 1; posicao <= k.participantes; posicao++)
                      _Mes(
                        mes: mesDaPosicao(k.dataInicio, posicao),
                        posicao: posicao,
                        ordem: _escolhas.indexOf(posicao),
                        aoTocar: () => _alternar(posicao),
                      ),
                  ],
                ),
              ),
              if (_erro != null) ...[
                const SizedBox(height: 10),
                KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
              ],
              const SizedBox(height: 14),
              FilledButton(
                onPressed: _escolhas.isEmpty || _aCarregar ? null : _submeter,
                child: _aCarregar
                    ? const SizedBox.square(
                        dimension: 22,
                        child: CircularProgressIndicator(strokeWidth: 2.5),
                      )
                    : const Text('Submeter candidatura'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _Mes extends StatelessWidget {
  const _Mes({
    required this.mes,
    required this.posicao,
    required this.ordem,
    required this.aoTocar,
  });

  final DateTime mes;
  final int posicao;

  /// Índice na lista de escolhas (-1 = não escolhido).
  final int ordem;
  final VoidCallback aoTocar;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final escolhido = ordem >= 0;
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Material(
        color: escolhido
            ? esquema.primaryContainer
            : esquema.surfaceContainerLowest,
        shape: RoundedRectangleBorder(
          borderRadius: const BorderRadius.all(Radius.circular(12)),
          side: BorderSide(
            color: escolhido ? esquema.primary : esquema.outlineVariant,
          ),
        ),
        child: InkWell(
          borderRadius: const BorderRadius.all(Radius.circular(12)),
          onTap: aoTocar,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
            child: Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        formatarMesAno(mes),
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                      Text(
                        'Posição $posicao',
                        style: TextStyle(
                          color: esquema.onSurfaceVariant,
                          fontSize: 12,
                        ),
                      ),
                    ],
                  ),
                ),
                if (escolhido)
                  Text(
                    '${ordem + 1}.ª escolha',
                    style: TextStyle(
                      color: esquema.primary,
                      fontWeight: FontWeight.w700,
                    ),
                  )
                else
                  Icon(Icons.radio_button_unchecked, color: esquema.outline),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Mockup 17 · Erro — excede a capacidade (regra 6.3). Os valores vêm do erro da API.
Future<void> mostrarExcedeCapacidade(
  BuildContext context,
  KixikilaMercado k,
  ProblemaApi erro,
) => showDialog<void>(
  context: context,
  builder: (contexto) {
    final tema = Theme.of(contexto);
    final compromisso = erro.inteiro('compromisso_atual') ?? 0;
    final total = erro.inteiro('total') ?? compromisso + k.contribuicaoMensal;
    final limite = erro.inteiro('limite') ?? 0;
    Widget linha(
      String rotulo,
      String valor, {
      Color? cor,
      bool forte = false,
    }) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        children: [
          Expanded(
            child: Text(
              rotulo,
              style: forte
                  ? const TextStyle(fontWeight: FontWeight.w700)
                  : TextStyle(color: tema.colorScheme.onSurfaceVariant),
            ),
          ),
          Text(
            valor,
            style: TextStyle(fontWeight: FontWeight.w700, color: cor),
          ),
        ],
      ),
    );
    return AlertDialog(
      icon: Icon(
        Icons.warning_amber_rounded,
        color: tema.colorScheme.error,
        size: 32,
      ),
      title: const Text('Esta kixikila excede a tua capacidade'),
      content: SizedBox(
        width: 360,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            linha('Já comprometido', formatarKz(compromisso)),
            linha(
              '${k.referencia} · ${k.bancoCriador}',
              '+ ${formatarKz(k.contribuicaoMensal)}',
            ),
            const Divider(),
            linha(
              'Total',
              formatarKz(total),
              cor: tema.colorScheme.error,
              forte: true,
            ),
            linha(
              'Limite (${k.nivel.mercado.toLowerCase()})',
              formatarKz(limite),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(contexto).pop(),
          child: const Text('Fechar'),
        ),
        FilledButton(
          onPressed: () {
            Navigator.of(contexto).pop();
            GoRouter.of(context).go('/mercado');
          },
          child: const Text('Ver kixikilas compatíveis'),
        ),
      ],
    );
  },
);
