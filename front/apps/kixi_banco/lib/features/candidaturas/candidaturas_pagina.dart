import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Separador escolhido na fila (B05): false = pendentes.
final decididasProvider = NotifierProvider<_Filtro, bool>(_Filtro.new);

class _Filtro extends Notifier<bool> {
  @override
  bool build() {
    ref.reiniciarComASessao();
    return false;
  }

  void escolher(bool decididas) => state = decididas;
}

final filaCandidaturasProvider =
    FutureProvider.autoDispose<List<CandidaturaNaFila>>((ref) {
      ref.exigirSessao();
      return ref
          .watch(candidaturasBancoProvider)
          .fila(decididas: ref.watch(decididasProvider));
    });

/// Mockup B05 · Candidaturas (RF-BKO-01, RF-CAN-04). Só o nome do cliente e o total do
/// compromisso global, sem dizer em que bancos (RNF-13).
class CandidaturasPagina extends ConsumerWidget {
  const CandidaturasPagina({super.key});

  Future<void> _aprovar(
    BuildContext context,
    WidgetRef ref,
    CandidaturaNaFila c,
  ) async {
    try {
      await ref.read(candidaturasBancoProvider).aprovar(c.id);
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Candidatura de ${c.cliente} aprovada.')),
        );
      }
    } on Object catch (e) {
      if (context.mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(textoErro(e))));
      }
    }
    ref.invalidate(filaCandidaturasProvider);
  }

  Future<void> _rejeitar(
    BuildContext context,
    WidgetRef ref,
    CandidaturaNaFila c,
  ) async {
    final rejeitada = await showDialog<bool>(
      context: context,
      builder: (_) => DialogoRejeitar(candidatura: c),
    );
    if (rejeitada ?? false) ref.invalidate(filaCandidaturasProvider);
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final decididas = ref.watch(decididasProvider);
    final fila = ref.watch(filaCandidaturasProvider);
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Wrap(
          spacing: 24,
          runSpacing: 16,
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.end,
          children: [
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  header: true,
                  child: Text(
                    'Candidaturas',
                    style: tema.textTheme.headlineSmall,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  'Clientes do banco que pediram para entrar numa kixikila.',
                  style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
                ),
              ],
            ),
            Wrap(
              spacing: 8,
              children: [
                for (final (valor, rotulo) in const [
                  (false, 'Pendentes'),
                  (true, 'Decididas'),
                ])
                  ChoiceChip(
                    label: Text(
                      valor == decididas && fila.hasValue
                          ? '$rotulo · ${fila.value!.length}'
                          : rotulo,
                    ),
                    selected: valor == decididas,
                    onSelected: (_) =>
                        ref.read(decididasProvider.notifier).escolher(valor),
                  ),
              ],
            ),
          ],
        ),
        const SizedBox(height: 20),
        fila.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (lista) => lista.isEmpty
              ? Padding(
                  padding: const EdgeInsets.all(32),
                  child: Center(
                    child: Text(
                      decididas
                          ? 'Ainda não há candidaturas decididas.'
                          : 'Sem candidaturas por decidir.',
                    ),
                  ),
                )
              : _Tabela(
                  lista: lista,
                  aoAprovar: (c) => _aprovar(context, ref, c),
                  aoRejeitar: (c) => _rejeitar(context, ref, c),
                ),
        ),
        const SizedBox(height: 20),
        const KixiCaixa(
          texto:
              'O compromisso global soma as kixikilas do cliente em todos os bancos. '
              'A Kixi já recusou automaticamente quem excede o limite.',
        ),
      ],
    );
  }
}

class _Tabela extends StatelessWidget {
  const _Tabela({
    required this.lista,
    required this.aoAprovar,
    required this.aoRejeitar,
  });

  final List<CandidaturaNaFila> lista;
  final void Function(CandidaturaNaFila) aoAprovar;
  final void Function(CandidaturaNaFila) aoRejeitar;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final suave = TextStyle(fontSize: 12.5, color: esquema.onSurfaceVariant);
    return Card(
      clipBehavior: Clip.antiAlias,
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: DataTable(
          columnSpacing: 24,
          horizontalMargin: 16,
          dataRowMinHeight: 64,
          dataRowMaxHeight: 72,
          columns: const [
            DataColumn(label: Text('Cliente')),
            DataColumn(label: Text('Kixikila')),
            DataColumn(label: Text('Contribuição'), numeric: true),
            DataColumn(label: Text('Compromisso global após adesão')),
            DataColumn(label: Text('Prazo')),
            DataColumn(label: Text('Decisão')),
          ],
          rows: [
            for (final c in lista)
              DataRow(
                cells: [
                  DataCell(
                    Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          c.cliente,
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                        Text(
                          c.salarioValidado == null
                              ? 'Sem salário em vigor'
                              : 'Salário ${formatarKz(c.salarioValidado!)}',
                          style: suave,
                        ),
                      ],
                    ),
                  ),
                  DataCell(
                    Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '${c.referencia} · ${c.bancoCriador}',
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                        Text(
                          '${c.nivel.rotulo} · ${c.meses} meses',
                          style: suave,
                        ),
                      ],
                    ),
                  ),
                  DataCell(
                    Text(
                      formatarKz(c.contribuicaoMensal),
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                  DataCell(_Compromisso(c: c)),
                  DataCell(
                    Text(c.pendente ? formatarData(c.prazo.toLocal()) : '—'),
                  ),
                  DataCell(
                    c.pendente
                        ? Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              FilledButton(
                                style: FilledButton.styleFrom(
                                  visualDensity: VisualDensity.compact,
                                ),
                                onPressed: () => aoAprovar(c),
                                child: const Text('Aprovar'),
                              ),
                              const SizedBox(width: 8),
                              OutlinedButton(
                                style: OutlinedButton.styleFrom(
                                  foregroundColor: esquema.error,
                                  visualDensity: VisualDensity.compact,
                                ),
                                onPressed: () => aoRejeitar(c),
                                child: const Text('Rejeitar'),
                              ),
                            ],
                          )
                        : KixiEstadoChip(c.estado),
                  ),
                ],
              ),
          ],
        ),
      ),
    );
  }
}

/// "250.000,00 de 255.000,00 · 98%" com a barra (amarela a partir de 90%).
class _Compromisso extends StatelessWidget {
  const _Compromisso({required this.c});

  final CandidaturaNaFila c;

  @override
  Widget build(BuildContext context) {
    final limite = c.limite;
    if (limite == null || limite <= 0) {
      return Text(formatarKz(c.compromissoGlobal));
    }
    final fracao = c.compromissoGlobal / limite;
    final perto = fracao >= 0.9;
    String kz(int v) => formatarKz(v).replaceAll(' Kz', '');
    return SizedBox(
      width: 200,
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  '${kz(c.compromissoGlobal)} de ${kz(limite)}',
                  style: const TextStyle(fontSize: 12.5),
                ),
              ),
              Text(
                '${(fracao * 100).round()}%',
                style: const TextStyle(
                  fontSize: 12.5,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
          const SizedBox(height: 6),
          ClipRRect(
            borderRadius: const BorderRadius.all(Radius.circular(4)),
            child: LinearProgressIndicator(
              value: fracao.clamp(0, 1).toDouble(),
              minHeight: 6,
              color: perto ? KixiCores.aviso : KixiCores.verde500,
              backgroundColor: KixiCores.linha2,
            ),
          ),
        ],
      ),
    );
  }
}

/// Mockup B06 · Rejeitar candidatura. O motivo é obrigatório; a mensagem aparece na app do
/// cliente (sem dados de terceiros).
class DialogoRejeitar extends ConsumerStatefulWidget {
  const DialogoRejeitar({super.key, required this.candidatura});

  final CandidaturaNaFila candidatura;

  @override
  ConsumerState<DialogoRejeitar> createState() => _DialogoRejeitarState();
}

class _DialogoRejeitarState extends ConsumerState<DialogoRejeitar> {
  MotivoRejeicao? _motivo;
  final _mensagem = TextEditingController();
  bool _aEnviar = false;
  String? _erro;

  @override
  void dispose() {
    _mensagem.dispose();
    super.dispose();
  }

  bool get _pronto =>
      _motivo != null &&
      (_motivo != MotivoRejeicao.outro || _mensagem.text.trim().isNotEmpty);

  Future<void> _rejeitar() async {
    setState(() {
      _aEnviar = true;
      _erro = null;
    });
    try {
      await ref
          .read(candidaturasBancoProvider)
          .rejeitar(widget.candidatura.id, _motivo!, _mensagem.text.trim());
      if (mounted) Navigator.pop(context, true);
    } on Object catch (e) {
      if (mounted) {
        setState(() {
          _erro = textoErro(e);
          _aEnviar = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.candidatura;
    final esquema = Theme.of(context).colorScheme;
    return AlertDialog(
      title: const Text('Rejeitar candidatura'),
      content: SizedBox(
        width: 460,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: esquema.surfaceContainerHighest,
                  borderRadius: const BorderRadius.all(Radius.circular(12)),
                ),
                child: Row(
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            c.cliente,
                            style: const TextStyle(fontWeight: FontWeight.w700),
                          ),
                          Text(
                            '${c.referencia} · ${c.bancoCriador} · '
                            '${formatarKz(c.contribuicaoMensal)}/mês',
                            style: TextStyle(
                              fontSize: 12.5,
                              color: esquema.onSurfaceVariant,
                            ),
                          ),
                        ],
                      ),
                    ),
                    const KixiEstadoChip('pendente'),
                  ],
                ),
              ),
              const SizedBox(height: 16),
              const Text(
                'Motivo',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
              RadioGroup<MotivoRejeicao>(
                groupValue: _motivo,
                onChanged: (m) => setState(() => _motivo = m),
                child: Column(
                  children: [
                    for (final m in MotivoRejeicao.values)
                      RadioListTile<MotivoRejeicao>(
                        value: m,
                        title: Text(m.rotulo),
                        dense: true,
                        contentPadding: EdgeInsets.zero,
                      ),
                  ],
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: _mensagem,
                maxLines: 3,
                maxLength: 500,
                onChanged: (_) => setState(() {}),
                decoration: const InputDecoration(
                  labelText: 'Mensagem para o cliente',
                  helperText:
                      'Visível na app do cliente. Sem números de documentos, '
                      'contas ou telefones, e-mails nem ligações.',
                  helperMaxLines: 2,
                ),
              ),
              if (_erro != null) ...[
                const SizedBox(height: 8),
                KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
              ],
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context, false),
          child: const Text('Cancelar'),
        ),
        FilledButton(
          style: FilledButton.styleFrom(backgroundColor: esquema.error),
          onPressed: _pronto && !_aEnviar ? _rejeitar : null,
          child: const Text('Rejeitar candidatura'),
        ),
      ],
    );
  }
}
