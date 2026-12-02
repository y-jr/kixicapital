import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'ordens_pagina.dart';

final mandatoProvider = FutureProvider.autoDispose.family<Mandato, String>((
  ref,
  id,
) {
  ref.exigirSessao();
  return ref.watch(mercadoProvider).mandato(id);
});

/// "Depois do salário (dia 23) · dez 2026 a mai 2027" (ecrã 14). Regra 6.2: o débito é
/// no dia de salários do banco ou nos dias úteis seguintes; as datas exatas estão no
/// calendário (ecrã 13).
String periodoDosDebitos(Mandato m) {
  String mes(DateTime d) => formatarMesAno(d, curto: true).toLowerCase();
  return 'Depois do salário (dia ${m.diaSalario}) · '
      '${mes(m.primeiroDebito)} a ${mes(m.ultimoDebito)}';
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

  /// Confirmação reforçada: o mandato assina-se com um código SMS (revisão S3).
  String? _desafio;
  final _codigo = TextEditingController();

  @override
  void dispose() {
    _codigo.dispose();
    super.dispose();
  }

  Future<void> _pedirCodigo(Mandato m) async {
    setState(() {
      _aEnviar = true;
      _erro = null;
    });
    try {
      final desafio = await ref
          .read(mercadoProvider)
          .pedirCodigoMandato(m.candidaturaId);
      if (mounted) setState(() => _desafio = desafio);
    } on Object catch (e) {
      if (mounted) setState(() => _erro = textoErro(e));
    } finally {
      if (mounted) setState(() => _aEnviar = false);
    }
  }

  Future<void> _assinar(Mandato m) async {
    setState(() {
      _aEnviar = true;
      _erro = null;
    });
    try {
      await ref
          .read(mercadoProvider)
          .assinarMandato(
            m.candidaturaId,
            versaoTexto: m.versaoTexto,
            desafioId: _desafio!,
            codigo: _codigo.text,
          );
      ref
        ..invalidate(minhasParticipacoesProvider)
        ..invalidate(mandatoProvider(widget.id));
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(const SnackBar(content: Text('Mandato assinado.')));
        context.go('/participacao/${widget.id}/calendario');
      }
    } on Object catch (e) {
      // Código errado ou expirado: pede-se outro.
      if (mounted) {
        setState(() {
          _erro = textoErro(e);
          _desafio = null;
          _codigo.clear();
        });
      }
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
                  else ...[
                    // O texto que se autoriza vem do servidor, que grava o seu SHA-256.
                    Container(
                      padding: const EdgeInsets.all(14),
                      decoration: BoxDecoration(
                        color: tema.colorScheme.surfaceContainerHighest,
                        borderRadius: const BorderRadius.all(
                          Radius.circular(12),
                        ),
                      ),
                      child: Text(m.texto, style: const TextStyle(height: 1.4)),
                    ),
                    if (m.assinarAte != null)
                      Padding(
                        padding: const EdgeInsets.only(top: 8),
                        child: Text(
                          'Assina até ${formatarData(m.assinarAte!)}.',
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                      ),
                    CheckboxListTile(
                      value: _autorizo,
                      onChanged: _desafio != null
                          ? null
                          : (v) => setState(() => _autorizo = v ?? false),
                      controlAffinity: ListTileControlAffinity.leading,
                      contentPadding: EdgeInsets.zero,
                      title: Text(
                        'Li e autorizo o ${m.banco} a debitar as contribuições '
                        'nas datas indicadas.',
                      ),
                    ),
                    if (_desafio != null) ...[
                      const SizedBox(height: 8),
                      Text(
                        'Enviámos um código por SMS para confirmar a assinatura.',
                        style: TextStyle(
                          color: tema.colorScheme.onSurfaceVariant,
                        ),
                      ),
                      const SizedBox(height: 8),
                      KixiCampoCodigo(
                        controlador: _codigo,
                        aoCompletar: (_) {
                          setState(() {});
                          if (!_aEnviar) _assinar(m);
                        },
                      ),
                    ],
                  ],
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
                child: _desafio == null
                    ? FilledButton(
                        onPressed: _autorizo && !_aEnviar
                            ? () => _pedirCodigo(m)
                            : null,
                        child: Text(_aEnviar ? 'A enviar…' : 'Assinar mandato'),
                      )
                    : FilledButton(
                        onPressed: _codigo.text.length == 6 && !_aEnviar
                            ? () => _assinar(m)
                            : null,
                        child: Text(
                          _aEnviar ? 'A assinar…' : 'Confirmar com o código',
                        ),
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
