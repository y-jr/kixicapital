import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import '../painel/painel_pagina.dart';
import 'lotes_pagina.dart';

final loteProvider = FutureProvider.autoDispose.family<LoteDetalhe, String>((
  ref,
  id,
) {
  ref.exigirSessao();
  return ref.watch(liquidacaoProvider).lote(id);
});

/// Mockup O06 · Detalhe e aprovação de um lote (RF-LIQ-03, RF-LIQ-04, TC-12). As contas
/// vêm mascaradas da API; a comparação com o razão também. Aprovar pede um código TOTP
/// novo (step-up) e quem gerou o lote não o aprova (quatro olhos).
class LotePagina extends ConsumerStatefulWidget {
  const LotePagina({super.key, required this.id});

  final String id;

  @override
  ConsumerState<LotePagina> createState() => _LotePaginaState();
}

class _LotePaginaState extends ConsumerState<LotePagina> {
  /// Uma chave por ação: se o Financeiro repetir depois de uma falha (rede, código
  /// errado), vai a mesma e o servidor não aprova nem recusa duas vezes (RNF-11).
  String? _chaveAprovar;
  String? _chaveRecusar;

  void _concluido(String mensagem) {
    ref
      ..invalidate(loteProvider(widget.id))
      ..invalidate(lotesProvider)
      ..invalidate(painelAdminProvider);
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(mensagem)));
  }

  Future<void> _aprovar(LoteDetalhe d) async {
    _chaveAprovar ??= ClienteApi.novaChaveIdempotencia();
    final aprovado = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => DialogoAprovarLote(detalhe: d, chave: _chaveAprovar!),
    );
    if ((aprovado ?? false) && mounted) {
      _chaveAprovar = null;
      _concluido('${d.lote.codigo} aprovado. Segue para o gateway.');
    }
  }

  Future<void> _recusar(LoteDetalhe d) async {
    _chaveRecusar ??= ClienteApi.novaChaveIdempotencia();
    final recusado = await showDialog<bool>(
      context: context,
      builder: (_) => DialogoRecusarLote(detalhe: d, chave: _chaveRecusar!),
    );
    if ((recusado ?? false) && mounted) {
      _chaveRecusar = null;
      _concluido('${d.lote.codigo} recusado. As instruções foram revogadas.');
    }
  }

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final detalhe = ref.watch(loteProvider(widget.id));
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: () => context.go('/lotes'),
            icon: const Icon(Icons.arrow_back, size: 16),
            label: Text(
              detalhe.hasValue
                  ? 'Lotes  /  ${detalhe.value!.lote.codigo}'
                  : 'Lotes',
            ),
          ),
        ),
        const SizedBox(height: 12),
        detalhe.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (d) {
            final l = d.lote;
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Wrap(
                  spacing: 24,
                  runSpacing: 12,
                  alignment: WrapAlignment.spaceBetween,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Semantics(
                          header: true,
                          child: Text(
                            'Lote ${l.codigo}',
                            style: tema.textTheme.headlineSmall,
                          ),
                        ),
                        const SizedBox(height: 4),
                        Text(
                          '${l.rotuloTipo} · ${l.banco} · data-valor '
                          '${formatarData(l.dataValor)} · gerado por ${l.autor} '
                          'a ${formatarDiaHora(l.geradoEm)}',
                          style: TextStyle(
                            color: tema.colorScheme.onSurfaceVariant,
                          ),
                        ),
                      ],
                    ),
                    KixiEstadoChip(l.estado),
                  ],
                ),
                const SizedBox(height: 16),
                if (l.motivoRecusa != null) ...[
                  KixiCaixa(
                    tipo: KixiCaixaTipo.aviso,
                    texto: 'Recusado: ${l.motivoRecusa}',
                  ),
                  const SizedBox(height: 16),
                ],
                if (l.erroEnvio != null) ...[
                  KixiCaixa(
                    tipo: KixiCaixaTipo.erro,
                    texto: 'Erro no envio: ${l.erroEnvio}',
                  ),
                  const SizedBox(height: 16),
                ],
                if (l.estado == 'envio_incerto') ...[
                  const KixiCaixa(
                    tipo: KixiCaixaTipo.aviso,
                    texto:
                        'Não se sabe se o banco recebeu o ficheiro. Confirme com o '
                        'banco e resolva a exceção "Envio incerto" nas Exceções.',
                  ),
                  const SizedBox(height: 16),
                ],
                _Instrucoes(detalhe: d),
                const SizedBox(height: 16),
                CaixaRazao(razao: d.razao),
                if (d.extrato != null || l.precisaExtrato) ...[
                  const SizedBox(height: 16),
                  CartaoExtrato(detalhe: d),
                ],
                if (l.porAprovar) ...[
                  const SizedBox(height: 20),
                  if (!l.podeAprovar) ...[
                    const KixiCaixa(
                      tipo: KixiCaixaTipo.aviso,
                      texto:
                          'Foi você que gerou este lote: tem de ser outro Financeiro '
                          'a aprová-lo (quatro olhos).',
                    ),
                    const SizedBox(height: 12),
                  ],
                  Wrap(
                    spacing: 12,
                    runSpacing: 12,
                    alignment: WrapAlignment.end,
                    children: [
                      OutlinedButton(
                        style: OutlinedButton.styleFrom(
                          foregroundColor: tema.colorScheme.error,
                          side: BorderSide(color: tema.colorScheme.error),
                        ),
                        onPressed: () => _recusar(d),
                        child: const Text('Recusar'),
                      ),
                      FilledButton.icon(
                        onPressed: l.podeAprovar ? () => _aprovar(d) : null,
                        icon: const Icon(Icons.send_outlined),
                        label: const Text('Aprovar e enviar'),
                      ),
                    ],
                  ),
                ],
              ],
            );
          },
        ),
      ],
    );
  }
}

/// "Extrato do banco de custódia" (O06): o último extrato da conta FLG com data igual ou
/// posterior à data-valor, contra o saldo do FLG no razão. Num lote que tira dinheiro do
/// FLG, sem extrato ou sem conferir, a API não deixa aprovar.
class CartaoExtrato extends StatelessWidget {
  const CartaoExtrato({super.key, required this.detalhe});

  final LoteDetalhe detalhe;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final esquema = tema.colorScheme;
    final x = detalhe.extrato;
    Widget linha(String rotulo, String valor, {Color? cor}) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        children: [
          Expanded(
            child: Text(
              rotulo,
              style: TextStyle(color: esquema.onSurfaceVariant),
            ),
          ),
          Flexible(
            child: Text(
              valor,
              textAlign: TextAlign.right,
              style: TextStyle(fontWeight: FontWeight.w700, color: cor),
            ),
          ),
        ],
      ),
    );
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Extrato do banco de custódia',
              style: tema.textTheme.titleMedium,
            ),
            const SizedBox(height: 8),
            if (x == null)
              const Text('Ainda não há extrato da conta FLG para este lote.')
            else ...[
              linha('Data do extrato', formatarData(x.data)),
              linha('Saldo do extrato', formatarKz(x.saldoFinal)),
              linha('Saldo do FLG no razão', formatarKz(x.saldoRazao)),
              linha(
                'Confere',
                x.confere ? 'Sim' : 'Não',
                cor: x.confere ? esquema.primary : esquema.error,
              ),
            ],
            if (detalhe.extratoPorConferir) ...[
              const SizedBox(height: 12),
              KixiCaixa(
                tipo: KixiCaixaTipo.aviso,
                texto: x == null
                    ? 'Falta o extrato do banco de custódia com data igual ou '
                          'posterior à data-valor. Este lote tira dinheiro do FLG e só '
                          'se aprova com o extrato a conferir com o razão.'
                    : 'O extrato não confere com o razão. Este lote tira dinheiro do '
                          'FLG e só se aprova depois de a diferença ser explicada.',
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// "Bate com o razão" (O06), com o que a API comparou.
class CaixaRazao extends StatelessWidget {
  const CaixaRazao({super.key, required this.razao});

  final ComparacaoRazao razao;

  @override
  Widget build(BuildContext context) {
    final n = razao.instrucoesQueConferem;
    final nao = razao.instrucoesQueNaoConferem;
    return razao.confere
        ? KixiCaixa(
            texto:
                'Bate com o razão: $n ${n == 1 ? 'instrução confere' : 'instruções conferem'} '
                'com os saldos do razão (total ${formatarKz(razao.totalLote)}).',
          )
        : KixiCaixa(
            tipo: KixiCaixaTipo.erro,
            texto:
                'Não bate com o razão: $nao '
                '${nao == 1 ? 'instrução não confere' : 'instruções não conferem'} '
                'com os saldos. Veja a coluna "Razão" antes de aprovar.',
          );
  }
}

class _Instrucoes extends StatelessWidget {
  const _Instrucoes({required this.detalhe});

  final LoteDetalhe detalhe;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    const tabular = TextStyle(fontFeatures: [FontFeature.tabularFigures()]);
    final l = detalhe.lote;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: DataTable(
              columnSpacing: 24,
              horizontalMargin: 16,
              columns: const [
                DataColumn(label: Text('Referência')),
                DataColumn(label: Text('Para')),
                DataColumn(label: Text('Kixikila')),
                DataColumn(label: Text('Valor (Kz)'), numeric: true),
                DataColumn(label: Text('Razão (Kz)'), numeric: true),
                DataColumn(label: Text('Estado')),
              ],
              rows: [
                for (final i in detalhe.instrucoes)
                  DataRow(
                    cells: [
                      DataCell(Text(i.referencia, style: tabular)),
                      DataCell(Text(i.paraQuem, style: tabular)),
                      DataCell(
                        Text(
                          i.referenciaKixikila == null
                              ? '—'
                              : i.cicloNumero == null
                              ? i.referenciaKixikila!
                              : '${i.referenciaKixikila} · ciclo ${i.cicloNumero}',
                        ),
                      ),
                      DataCell(
                        Text(
                          formatarKz(i.valor).replaceAll(' Kz', ''),
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                      ),
                      DataCell(
                        Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(
                              i.saldoRazao == null
                                  ? '—'
                                  : formatarKz(i.saldoRazao!)
                                        .replaceAll(' Kz', ''),
                            ),
                            if (i.confere != null) ...[
                              const SizedBox(width: 6),
                              Icon(
                                i.confere!
                                    ? Icons.check_circle_outline
                                    : Icons.error_outline,
                                size: 18,
                                color: i.confere!
                                    ? esquema.primary
                                    : esquema.error,
                                semanticLabel: i.confere!
                                    ? 'Confere'
                                    : 'Não confere',
                              ),
                            ],
                          ],
                        ),
                      ),
                      DataCell(KixiEstadoChip(i.estado)),
                    ],
                  ),
              ],
            ),
          ),
          const Divider(height: 1),
          Padding(
            padding: const EdgeInsets.all(16),
            child: Text(
              '${l.registos} ${l.registos == 1 ? 'registo' : 'registos'} · '
              '${formatarKz(l.total)}',
              style: TextStyle(
                fontWeight: FontWeight.w700,
                color: esquema.onSurfaceVariant,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// O06 · "Aprovar lote" com o código da aplicação autenticadora (step-up, TC-12).
class DialogoAprovarLote extends ConsumerStatefulWidget {
  const DialogoAprovarLote({
    super.key,
    required this.detalhe,
    required this.chave,
  });

  final LoteDetalhe detalhe;

  /// A mesma em cada nova tentativa (RNF-11).
  final String chave;

  @override
  ConsumerState<DialogoAprovarLote> createState() => _DialogoAprovarLoteState();
}

class _DialogoAprovarLoteState extends ConsumerState<DialogoAprovarLote> {
  final _codigo = TextEditingController();
  bool _aEnviar = false;
  String? _erro;

  @override
  void dispose() {
    _codigo.dispose();
    super.dispose();
  }

  bool get _pronto => RegExp(r'^\d{6,8}$').hasMatch(_codigo.text);

  Future<void> _aprovar() async {
    setState(() {
      _aEnviar = true;
      _erro = null;
    });
    try {
      await ref
          .read(liquidacaoProvider)
          .aprovarLote(
            widget.detalhe.lote.id,
            codigoTotp: _codigo.text,
            chave: widget.chave,
          );
      if (mounted) Navigator.pop(context, true);
    } on Object catch (e) {
      if (mounted) {
        setState(() {
          _erro = textoErroLote(e, kz: formatarKz);
          _aEnviar = false;
          _codigo.clear();
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final d = widget.detalhe;
    final l = d.lote;
    return AlertDialog(
      title: Text('Aprovar lote ${l.codigo}'),
      content: SizedBox(
        width: 520,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                '${l.rotuloTipo} · ${l.banco} · ${l.registos} '
                '${l.registos == 1 ? 'registo' : 'registos'} · ${formatarKz(l.total)}',
              ),
              const SizedBox(height: 12),
              CaixaRazao(razao: d.razao),
              const SizedBox(height: 16),
              TextField(
                controller: _codigo,
                autofocus: true,
                keyboardType: TextInputType.number,
                inputFormatters: [
                  FilteringTextInputFormatter.digitsOnly,
                  LengthLimitingTextInputFormatter(8),
                ],
                onChanged: (_) => setState(() {}),
                onSubmitted: (_) => _pronto && !_aEnviar ? _aprovar() : null,
                decoration: InputDecoration(
                  labelText: 'Código da aplicação autenticadora',
                  prefixIcon: const Icon(Icons.key_outlined),
                  helperText:
                      'Gerado por ${l.autor}. Quem gera um lote não o pode aprovar. '
                      'Use um código novo, não o do início de sessão.',
                  helperMaxLines: 3,
                ),
              ),
              if (_erro != null) ...[
                const SizedBox(height: 12),
                KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
              ],
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: _aEnviar ? null : () => Navigator.pop(context, false),
          child: const Text('Cancelar'),
        ),
        FilledButton.icon(
          onPressed: _pronto && !_aEnviar ? _aprovar : null,
          icon: const Icon(Icons.send_outlined),
          label: const Text('Aprovar e enviar'),
        ),
      ],
    );
  }
}

/// O06 · "Recusar": o lote não sai; as instruções são revogadas e o job seguinte gera
/// outro, com referências novas. O motivo é obrigatório.
class DialogoRecusarLote extends ConsumerStatefulWidget {
  const DialogoRecusarLote({
    super.key,
    required this.detalhe,
    required this.chave,
  });

  final LoteDetalhe detalhe;
  final String chave;

  @override
  ConsumerState<DialogoRecusarLote> createState() => _DialogoRecusarLoteState();
}

class _DialogoRecusarLoteState extends ConsumerState<DialogoRecusarLote> {
  final _motivo = TextEditingController();
  bool _aEnviar = false;
  String? _erro;

  @override
  void dispose() {
    _motivo.dispose();
    super.dispose();
  }

  bool get _pronto => _motivo.text.trim().length >= 3;

  Future<void> _recusar() async {
    setState(() {
      _aEnviar = true;
      _erro = null;
    });
    try {
      await ref
          .read(liquidacaoProvider)
          .recusarLote(
            widget.detalhe.lote.id,
            motivo: _motivo.text.trim(),
            chave: widget.chave,
          );
      if (mounted) Navigator.pop(context, true);
    } on Object catch (e) {
      if (mounted) {
        setState(() {
          _erro = textoErroLote(e, kz: formatarKz);
          _aEnviar = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    return AlertDialog(
      title: Text('Recusar lote ${widget.detalhe.lote.codigo}'),
      content: SizedBox(
        width: 480,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text(
              'O lote não sai para o banco: as instruções são revogadas e o job '
              'seguinte gera um lote novo, com referências novas.',
            ),
            const SizedBox(height: 16),
            TextField(
              controller: _motivo,
              autofocus: true,
              maxLines: 3,
              maxLength: 500,
              onChanged: (_) => setState(() {}),
              decoration: const InputDecoration(
                labelText: 'Motivo da recusa',
                helperText: 'Obrigatório. Fica na auditoria.',
              ),
            ),
            if (_erro != null) ...[
              const SizedBox(height: 8),
              KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: _aEnviar ? null : () => Navigator.pop(context, false),
          child: const Text('Cancelar'),
        ),
        FilledButton(
          style: FilledButton.styleFrom(backgroundColor: esquema.error),
          onPressed: _pronto && !_aEnviar ? _recusar : null,
          child: const Text('Recusar lote'),
        ),
      ],
    );
  }
}
