import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Filtros do O09.
final filtroAuditoriaProvider =
    NotifierProvider<FiltroAuditoriaNotifier, FiltroAuditoria>(
      FiltroAuditoriaNotifier.new,
    );

class FiltroAuditoriaNotifier extends Notifier<FiltroAuditoria> {
  @override
  FiltroAuditoria build() {
    ref.reiniciarComASessao();
    return const FiltroAuditoria();
  }

  // ignore: use_setters_to_change_properties
  void mudar(FiltroAuditoria filtro) => state = filtro;
}

/// As páginas carregadas da pesquisa atual. Mudar os filtros recomeça do início; "Carregar
/// mais" acrescenta a página seguinte com o mesmo intervalo de datas.
final resultadosAuditoriaProvider =
    AsyncNotifierProvider.autoDispose<
      ResultadosAuditoria,
      ({List<LinhaAuditoria> itens, String? cursor})
    >(ResultadosAuditoria.new);

class ResultadosAuditoria
    extends AsyncNotifier<({List<LinhaAuditoria> itens, String? cursor})> {
  late DateTime _agora;

  @override
  Future<({List<LinhaAuditoria> itens, String? cursor})> build() async {
    ref.exigirSessao();
    final filtro = ref.watch(filtroAuditoriaProvider);
    _agora = DateTime.now();
    final pagina = await ref
        .read(auditoriaProvider)
        .pesquisar(filtro, agora: _agora);
    return (itens: pagina.itens, cursor: pagina.proximoCursor);
  }

  Future<void> carregarMais() async {
    final atual = state.value;
    if (atual == null || atual.cursor == null) return;
    final pagina = await ref
        .read(auditoriaProvider)
        .pesquisar(
          ref.read(filtroAuditoriaProvider),
          agora: _agora,
          cursor: atual.cursor,
        );
    state = AsyncData((
      itens: [...atual.itens, ...pagina.itens],
      cursor: pagina.proximoCursor,
    ));
  }
}

/// A linha aberta no painel lateral.
final linhaAuditoriaEscolhidaProvider =
    NotifierProvider<LinhaAuditoriaEscolhida, LinhaAuditoria?>(
      LinhaAuditoriaEscolhida.new,
    );

class LinhaAuditoriaEscolhida extends Notifier<LinhaAuditoria?> {
  @override
  LinhaAuditoria? build() {
    ref.reiniciarComASessao();
    return null;
  }

  // ignore: use_setters_to_change_properties
  void escolher(LinhaAuditoria? linha) => state = linha;
}

const _periodos = [
  (7, 'Últimos 7 dias'),
  (30, 'Últimos 30 dias'),
  (92, 'Últimos 92 dias'),
];

const _papeis = {
  'banco_analista': 'analista',
  'banco_supervisor': 'supervisor',
  'kixi_operador': 'operador',
  'kixi_financeiro': 'financeiro',
  'kixi_compliance': 'compliance',
};

/// "Ana Neto · financeiro", "Carlos Mendes · BAI", "Participante", "kixi-worker".
String descreverAtor(LinhaAuditoria l) => switch (l.quem.tipo) {
  'operador' => [
    l.quem.nome ?? 'Operador removido',
    l.quem.banco ?? _papeis[l.quem.papel] ?? l.quem.papel ?? '',
  ].where((p) => p.isNotEmpty).join(' · '),
  'participante' => 'Participante',
  _ => l.ator.startsWith('job:') ? 'kixi-worker' : l.ator,
};

String _acao(String acao) => acao.replaceAll('_', ' ');

String _curto(String id) => id.length > 12 ? '${id.substring(0, 8)}…' : id;

/// Mockup O09 · Auditoria (RF-BKO-06). Só leitura, só Compliance. A própria consulta fica
/// registada na auditoria.
class AuditoriaPagina extends ConsumerWidget {
  const AuditoriaPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final filtro = ref.watch(filtroAuditoriaProvider);
    final resultados = ref.watch(resultadosAuditoriaProvider);
    final escolhida = ref.watch(linhaAuditoriaEscolhidaProvider);
    final largo = MediaQuery.sizeOf(context).width >= 1200;
    final tabela = resultados.when(
      loading: () => const Padding(
        padding: EdgeInsets.all(32),
        child: Center(child: CircularProgressIndicator()),
      ),
      error: (e, _) => KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
      data: (r) => r.itens.isEmpty
          ? const Padding(
              padding: EdgeInsets.all(32),
              child: Center(child: Text('Sem registos com estes filtros.')),
            )
          : Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                _Tabela(
                  linhas: r.itens,
                  escolhida: escolhida?.id,
                  aoEscolher: ref
                      .read(linhaAuditoriaEscolhidaProvider.notifier)
                      .escolher,
                ),
                if (r.cursor != null) ...[
                  const SizedBox(height: 12),
                  Center(
                    child: OutlinedButton(
                      onPressed: () => ref
                          .read(resultadosAuditoriaProvider.notifier)
                          .carregarMais(),
                      child: const Text('Carregar mais'),
                    ),
                  ),
                ],
              ],
            ),
    );
    final detalhe = escolhida == null
        ? null
        : DetalheAuditoria(key: ValueKey(escolhida.id), linha: escolhida);
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Semantics(
          header: true,
          child: Text('Auditoria', style: tema.textTheme.headlineSmall),
        ),
        const SizedBox(height: 4),
        Text(
          'Registo só de acrescento de todas as ações · retenção de 10 anos',
          style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
        ),
        const SizedBox(height: 16),
        _Filtros(filtro: filtro),
        const SizedBox(height: 20),
        if (largo && detalhe != null)
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(child: tabela),
              const SizedBox(width: 20),
              SizedBox(width: 440, child: detalhe),
            ],
          )
        else ...[
          tabela,
          if (detalhe != null) ...[const SizedBox(height: 20), detalhe],
        ],
      ],
    );
  }
}

class _Filtros extends ConsumerStatefulWidget {
  const _Filtros({required this.filtro});

  final FiltroAuditoria filtro;

  @override
  ConsumerState<_Filtros> createState() => _FiltrosState();
}

class _FiltrosState extends ConsumerState<_Filtros> {
  late final _ator = TextEditingController(text: widget.filtro.ator);
  late final _entidade = TextEditingController(text: widget.filtro.entidade);
  late final _entidadeId = TextEditingController(
    text: widget.filtro.entidadeId,
  );

  @override
  void dispose() {
    _ator.dispose();
    _entidade.dispose();
    _entidadeId.dispose();
    super.dispose();
  }

  void _aplicar() {
    ref.read(linhaAuditoriaEscolhidaProvider.notifier).escolher(null);
    ref
        .read(filtroAuditoriaProvider.notifier)
        .mudar(
          widget.filtro.copiar(
            ator: () => _ator.text,
            entidade: () => _entidade.text,
            entidadeId: () => _entidadeId.text,
          ),
        );
  }

  Widget _campo(TextEditingController c, String rotulo, double largura) =>
      SizedBox(
        width: largura,
        child: TextField(
          controller: c,
          decoration: InputDecoration(labelText: rotulo, isDense: true),
          onSubmitted: (_) => _aplicar(),
        ),
      );

  @override
  Widget build(BuildContext context) => Wrap(
    spacing: 8,
    runSpacing: 8,
    crossAxisAlignment: WrapCrossAlignment.center,
    children: [
      for (final (dias, rotulo) in _periodos)
        ChoiceChip(
          label: Text(rotulo),
          selected: widget.filtro.dias == dias,
          onSelected: (_) {
            ref.read(linhaAuditoriaEscolhidaProvider.notifier).escolher(null);
            ref
                .read(filtroAuditoriaProvider.notifier)
                .mudar(widget.filtro.copiar(dias: dias));
          },
        ),
      const SizedBox(width: 8),
      _campo(_ator, 'Ator (papel:id)', 260),
      _campo(_entidade, 'Entidade', 160),
      _campo(_entidadeId, 'Id da entidade', 220),
      FilledButton.tonal(onPressed: _aplicar, child: const Text('Filtrar')),
    ],
  );
}

class _Tabela extends StatelessWidget {
  const _Tabela({
    required this.linhas,
    required this.escolhida,
    required this.aoEscolher,
  });

  final List<LinhaAuditoria> linhas;
  final String? escolhida;
  final void Function(LinhaAuditoria?) aoEscolher;

  @override
  Widget build(BuildContext context) => Card(
    clipBehavior: Clip.antiAlias,
    child: SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: DataTable(
        showCheckboxColumn: false,
        columnSpacing: 24,
        horizontalMargin: 16,
        columns: const [
          DataColumn(label: Text('Data e hora')),
          DataColumn(label: Text('Ator')),
          DataColumn(label: Text('Ação')),
          DataColumn(label: Text('Entidade')),
        ],
        rows: [
          for (final l in linhas)
            DataRow(
              selected: l.id == escolhida,
              onSelectChanged: (_) => aoEscolher(l),
              cells: [
                DataCell(Text(formatarDiaHora(l.em))),
                DataCell(Text(descreverAtor(l))),
                DataCell(Text(_acao(l.acao))),
                DataCell(
                  Text(
                    '${l.entidade}/${_curto(l.entidadeId)}',
                    style: const TextStyle(fontFamily: 'monospace'),
                  ),
                ),
              ],
            ),
        ],
      ),
    ),
  );
}

/// O painel lateral do O09: quem, quando, de onde e o que mudou.
class DetalheAuditoria extends StatelessWidget {
  const DetalheAuditoria({super.key, required this.linha});

  final LinhaAuditoria linha;

  static String _valor(Object? v) => v == null ? 'null' : jsonEncode(v);

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final alteracoes = linha.alteracoes;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Semantics(
              header: true,
              child: Text(_acao(linha.acao), style: tema.textTheme.titleMedium),
            ),
            const SizedBox(height: 12),
            _Dado('Ator', descreverAtor(linha)),
            _Dado('Identificador', linha.ator, mono: true),
            _Dado('Quando', formatarDiaHora(linha.em)),
            _Dado(
              'Entidade',
              '${linha.entidade}/${linha.entidadeId}',
              mono: true,
            ),
            if (linha.ip != null) _Dado('IP', linha.ip!, mono: true),
            if (linha.idCorrelacao != null)
              _Dado('Correlação', linha.idCorrelacao!, mono: true),
            const SizedBox(height: 12),
            Text('Alteração', style: tema.textTheme.titleSmall),
            const SizedBox(height: 8),
            if (alteracoes.isEmpty)
              Text(
                'Sem campos alterados.',
                style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
              )
            else
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: KixiCores.fundo,
                  border: Border.all(color: KixiCores.linha),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    for (final (campo, antes, depois) in alteracoes)
                      Padding(
                        padding: const EdgeInsets.symmetric(vertical: 2),
                        child: Text.rich(
                          TextSpan(
                            style: const TextStyle(
                              fontFamily: 'monospace',
                              height: 1.6,
                            ),
                            children: [
                              TextSpan(text: '$campo: '),
                              TextSpan(
                                text: _valor(antes),
                                style: const TextStyle(
                                  color: KixiCores.alertaEscuro,
                                ),
                              ),
                              const TextSpan(text: ' → '),
                              TextSpan(
                                text: _valor(depois),
                                style: const TextStyle(
                                  color: KixiCores.verde700,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                  ],
                ),
              ),
            const SizedBox(height: 12),
            const KixiCaixa(
              texto: 'BI, NIF e n.º de conta nunca aparecem em claro na auditoria.',
            ),
          ],
        ),
      ),
    );
  }
}

class _Dado extends StatelessWidget {
  const _Dado(this.rotulo, this.valor, {this.mono = false});

  final String rotulo;
  final String valor;
  final bool mono;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 4),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          width: 120,
          child: Text(
            rotulo,
            style: TextStyle(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
        ),
        Expanded(
          child: SelectableText(
            valor,
            style: TextStyle(
              fontWeight: FontWeight.w600,
              fontFamily: mono ? 'monospace' : null,
            ),
          ),
        ),
      ],
    ),
  );
}
