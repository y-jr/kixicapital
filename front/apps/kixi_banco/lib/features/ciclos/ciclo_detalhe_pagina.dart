import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'ciclos_pagina.dart';

final cicloProvider = FutureProvider.autoDispose.family<CicloDoBanco, String>((
  ref,
  id,
) {
  ref.exigirSessao();
  return ref.watch(ciclosBancoProvider).ciclo(id);
});

/// "executado", "recusado · SALDO_INSUFICIENTE" (coluna Retorno do B08).
String textoRetorno(RetornoInstrucao? r) {
  if (r == null) return '—';
  final estado = switch (r.estado) {
    'executada' => 'executado',
    'recusada' => 'recusado',
    'pendente' => 'por enviar',
    'enviada' => 'à espera do retorno',
    'revogada' => 'revogado',
    _ => r.estado,
  };
  return r.motivo == null ? estado : '$estado · ${r.motivo}';
}

/// Mockup B08 · Ciclo com as contribuições dos clientes do banco (RF-BKO-02, LIQ-05). Só o
/// que a API devolve para o banco do operador: nome, referência, valor, retorno e estado
/// (TC-17, RNF-13). O supervisor reporta o incumprimento de um cliente (regra 6.5); isso
/// bloqueia novas candidaturas do participante até a exceção ser resolvida pela Kixi.
class CicloDetalhePagina extends ConsumerStatefulWidget {
  const CicloDetalhePagina({super.key, required this.id});

  final String id;

  @override
  ConsumerState<CicloDetalhePagina> createState() => _CicloDetalhePaginaState();
}

class _CicloDetalhePaginaState extends ConsumerState<CicloDetalhePagina> {
  /// Uma chave por contribuição: se o pedido falhar e o supervisor repetir, vai a mesma
  /// (RNF-11) e o servidor devolve a mesma exceção.
  final _chaves = <String, String>{};
  String? _aEnviar;

  Future<void> _reportar(ContribuicaoCliente c) async {
    final confirmado = await showDialog<bool>(
      context: context,
      builder: (contexto) => AlertDialog(
        title: const Text('Reportar incumprimento'),
        content: SizedBox(
          width: 440,
          child: Text(
            '${c.cliente} não pagou a contribuição de ${formatarKz(c.valor)} '
            '(${c.referencia ?? 'sem referência'}).\n\n'
            'A Kixi abre uma exceção e o cliente fica sem poder fazer novas '
            'candidaturas até a situação ser resolvida. Confirme só depois de '
            'verificar a conta do cliente.',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(contexto, false),
            child: const Text('Cancelar'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: Theme.of(contexto).colorScheme.error,
            ),
            onPressed: () => Navigator.pop(contexto, true),
            child: const Text('Confirmar incumprimento'),
          ),
        ],
      ),
    );
    if (!(confirmado ?? false) || !mounted) return;
    final id = c.contribuicaoId!;
    final chave = _chaves[id] ??= ClienteApi.novaChaveIdempotencia();
    setState(() => _aEnviar = id);
    try {
      await ref
          .read(ciclosBancoProvider)
          .reportarIncumprimento(id, chave: chave);
      _chaves.remove(id);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Incumprimento de ${c.cliente} reportado.')),
        );
      }
      ref
        ..invalidate(cicloProvider(widget.id))
        ..invalidate(ciclosProvider);
    } on Object catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(textoErro(e))));
      }
    } finally {
      if (mounted) setState(() => _aEnviar = null);
    }
  }

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final ciclo = ref.watch(cicloProvider(widget.id));
    final supervisor =
        ref.watch(utilizadorAtualProvider).value?.papel ==
        Papel.bancoSupervisor;
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: () => context.go('/ciclos'),
            icon: const Icon(Icons.arrow_back, size: 16),
            label: Text(
              ciclo.hasValue
                  ? 'Ciclos  /  ${ciclo.value!.ciclo.referencia} · '
                        'ciclo ${ciclo.value!.ciclo.numero}'
                  : 'Ciclos',
            ),
          ),
        ),
        const SizedBox(height: 12),
        ciclo.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (d) {
            final c = d.ciclo;
            final falhas = d.contribuicoes
                .where((x) => x.estado == 'falha')
                .length;
            final creditadas = d.contribuicoes
                .where((x) => x.estado == 'creditada')
                .length;
            final total = d.contribuicoes.fold(0, (s, x) => s + x.valor);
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
                            '${c.referencia} · ciclo ${c.numero} · '
                            'D0 ${diaMes(c.dataLiquidacao)}',
                            style: tema.textTheme.headlineSmall,
                          ),
                        ),
                        const SizedBox(height: 4),
                        Text(
                          '${formatarMesAno(c.dataLiquidacao)} · ${c.clientes} '
                          '${c.clientes == 1 ? 'débito' : 'débitos'} · '
                          '${formatarKz(c.valor)} · D−5 ${diaMes(c.dataInstrucao)}',
                          style: TextStyle(
                            color: tema.colorScheme.onSurfaceVariant,
                          ),
                        ),
                      ],
                    ),
                    KixiEstadoChip(c.estado),
                  ],
                ),
                const SizedBox(height: 16),
                if (c.emFalta > 0) ...[
                  KixiCaixa(
                    tipo: KixiCaixaTipo.erro,
                    texto:
                        '${c.emFalta == 1 ? '1 contribuição não foi creditada' : '${c.emFalta} contribuições não foram creditadas'} '
                        'no FLG. O pagamento da cabeça da kixikila fica suspenso até o '
                        'crédito chegar'
                        '${c.excecoesAbertas > 0 ? ' (${c.excecoesAbertas} ${c.excecoesAbertas == 1 ? 'exceção' : 'exceções'} por resolver)' : ''}.',
                  ),
                  const SizedBox(height: 16),
                ] else if (c.excecoesAbertas > 0) ...[
                  KixiCaixa(
                    tipo: KixiCaixaTipo.aviso,
                    texto:
                        '${c.excecoesAbertas} '
                        '${c.excecoesAbertas == 1 ? 'exceção' : 'exceções'} por '
                        'resolver neste ciclo.',
                  ),
                  const SizedBox(height: 16),
                ],
                if (d.contribuicoes.isEmpty)
                  const Padding(
                    padding: EdgeInsets.all(32),
                    child: Center(
                      child: Text('Sem contribuições neste ciclo.'),
                    ),
                  )
                else
                  _Tabela(
                    contribuicoes: d.contribuicoes,
                    supervisor: supervisor,
                    aEnviar: _aEnviar,
                    aoReportar: _reportar,
                    rodape:
                        '${d.contribuicoes.length} instruções · $creditadas '
                        '${creditadas == 1 ? 'creditada' : 'creditadas'} · $falhas '
                        '${falhas == 1 ? 'falha' : 'falhas'} · ${formatarKz(total)}',
                  ),
                if (!supervisor) ...[
                  const SizedBox(height: 16),
                  const KixiCaixa(
                    texto:
                        'Só o supervisor do banco pode reportar o incumprimento de um '
                        'cliente.',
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

class _Tabela extends StatelessWidget {
  const _Tabela({
    required this.contribuicoes,
    required this.supervisor,
    required this.aEnviar,
    required this.aoReportar,
    required this.rodape,
  });

  final List<ContribuicaoCliente> contribuicoes;
  final bool supervisor;
  final String? aEnviar;
  final void Function(ContribuicaoCliente) aoReportar;
  final String rodape;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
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
              columns: [
                const DataColumn(label: Text('Cliente')),
                const DataColumn(label: Text('Referência da instrução')),
                const DataColumn(label: Text('Valor (Kz)'), numeric: true),
                const DataColumn(label: Text('Retorno')),
                const DataColumn(label: Text('Estado')),
                if (supervisor) const DataColumn(label: Text('Ação')),
              ],
              rows: [
                for (final c in contribuicoes)
                  DataRow(
                    cells: [
                      DataCell(
                        Text(
                          c.cliente,
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                      ),
                      DataCell(
                        Text(
                          c.referencia ?? '—',
                          style: const TextStyle(
                            fontFeatures: [FontFeature.tabularFigures()],
                          ),
                        ),
                      ),
                      DataCell(Text(formatarKz(c.valor).replaceAll(' Kz', ''))),
                      DataCell(
                        Text(
                          textoRetorno(c.retorno),
                          style: c.retorno?.estado == 'recusada'
                              ? TextStyle(
                                  color: esquema.error,
                                  fontWeight: FontWeight.w700,
                                )
                              : null,
                        ),
                      ),
                      DataCell(KixiEstadoChip(c.estado)),
                      if (supervisor)
                        DataCell(
                          c.incumprimentoReportado
                              ? Text(
                                  'Incumprimento reportado',
                                  style: TextStyle(
                                    color: esquema.error,
                                    fontWeight: FontWeight.w600,
                                  ),
                                )
                              : c.podeReportar
                              ? OutlinedButton(
                                  style: OutlinedButton.styleFrom(
                                    foregroundColor: esquema.error,
                                    visualDensity: VisualDensity.compact,
                                    minimumSize: const Size(64, 40),
                                  ),
                                  onPressed: aEnviar == null
                                      ? () => aoReportar(c)
                                      : null,
                                  child: const Text('Reportar incumprimento'),
                                )
                              : const Text('—'),
                        ),
                    ],
                  ),
              ],
            ),
          ),
          const Divider(height: 1),
          Padding(
            padding: const EdgeInsets.all(16),
            child: Text(
              rodape,
              style: TextStyle(
                fontWeight: FontWeight.w600,
                color: esquema.onSurfaceVariant,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
