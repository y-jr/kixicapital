import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import '../painel/painel_pagina.dart';

/// Filtros do O07: (estado, tipo). Por omissão, as que estão por resolver.
final filtroExcecoesProvider =
    NotifierProvider<FiltroExcecoes, (String, String?)>(FiltroExcecoes.new);

class FiltroExcecoes extends Notifier<(String, String?)> {
  @override
  (String, String?) build() {
    ref.reiniciarComASessao();
    return ('por_resolver', null);
  }

  void estado(String estado) => state = (estado, state.$2);

  void tipo(String? tipo) => state = (state.$1, tipo);
}

final excecoesProvider = FutureProvider.autoDispose<List<ExcecaoResumo>>((ref) {
  ref.exigirSessao();
  final (estado, tipo) = ref.watch(filtroExcecoesProvider);
  return ref.watch(liquidacaoProvider).excecoes(estado: estado, tipo: tipo);
});

final excecaoProvider = FutureProvider.autoDispose
    .family<ExcecaoDetalhe, String>((ref, id) {
      ref.exigirSessao();
      return ref.watch(liquidacaoProvider).excecao(id);
    });

/// A exceção aberta no painel lateral.
final excecaoEscolhidaProvider = NotifierProvider<ExcecaoEscolhida, String?>(
  ExcecaoEscolhida.new,
);

class ExcecaoEscolhida extends Notifier<String?> {
  @override
  String? build() {
    ref.reiniciarComASessao();
    return null;
  }

  void escolher(String? id) => state = id;
}

const _filtrosEstado = [
  ('por_resolver', 'Por resolver'),
  ('aberta', 'Abertas'),
  ('escalada', 'Escaladas'),
  ('resolvida', 'Resolvidas'),
];

/// Mockup O07 · Exceções (RF-LIQ-05, regra 6.5). A resolução manual regista o que foi feito
/// fora da plataforma: **não lança dinheiro** (só o retorno do banco credita uma
/// contribuição). Nenhum participante é bloqueado aqui: só o banco reporta incumprimento.
class ExcecoesPagina extends ConsumerWidget {
  const ExcecoesPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final (estado, tipo) = ref.watch(filtroExcecoesProvider);
    final filtro = ref.read(filtroExcecoesProvider.notifier);
    final lista = ref.watch(excecoesProvider);
    final escolhida = ref.watch(excecaoEscolhidaProvider);
    final largo = MediaQuery.sizeOf(context).width >= 1200;
    final tabela = lista.when(
      loading: () => const Padding(
        padding: EdgeInsets.all(32),
        child: Center(child: CircularProgressIndicator()),
      ),
      error: (e, _) => KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
      data: (l) => l.isEmpty
          ? const Padding(
              padding: EdgeInsets.all(32),
              child: Center(child: Text('Sem exceções com estes filtros.')),
            )
          : _Tabela(
              excecoes: l,
              escolhida: escolhida,
              aoEscolher: ref.read(excecaoEscolhidaProvider.notifier).escolher,
            ),
    );
    final detalhe = escolhida == null
        ? null
        : DetalheExcecao(key: ValueKey(escolhida), id: escolhida);
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Semantics(
          header: true,
          child: Text('Exceções', style: tema.textTheme.headlineSmall),
        ),
        const SizedBox(height: 4),
        Text(
          'Contribuições em falta, incumprimentos reportados pelos bancos, ficheiros '
          'rejeitados e pagamentos falhados.',
          style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
        ),
        const SizedBox(height: 16),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            for (final (valor, rotulo) in _filtrosEstado)
              ChoiceChip(
                label: Text(
                  valor == estado && lista.hasValue
                      ? '$rotulo · ${lista.value!.length}'
                      : rotulo,
                ),
                selected: valor == estado,
                onSelected: (_) => filtro.estado(valor),
              ),
            const SizedBox(width: 8),
            SizedBox(
              width: 300,
              child: DropdownButtonFormField<String?>(
                initialValue: tipo,
                isDense: true,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Tipo'),
                items: [
                  const DropdownMenuItem(child: Text('Todos os tipos')),
                  for (final e in rotulosTipoExcecao.entries)
                    DropdownMenuItem(value: e.key, child: Text(e.value)),
                ],
                onChanged: filtro.tipo,
              ),
            ),
          ],
        ),
        const SizedBox(height: 20),
        if (largo && detalhe != null)
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(child: tabela),
              const SizedBox(width: 20),
              SizedBox(width: 480, child: detalhe),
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

class _Tabela extends StatelessWidget {
  const _Tabela({
    required this.excecoes,
    required this.escolhida,
    required this.aoEscolher,
  });

  final List<ExcecaoResumo> excecoes;
  final String? escolhida;
  final void Function(String?) aoEscolher;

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
          DataColumn(label: Text('Tipo')),
          DataColumn(label: Text('Referência')),
          DataColumn(label: Text('Banco')),
          DataColumn(label: Text('Aberta')),
          DataColumn(label: Text('Estado')),
        ],
        rows: [
          for (final e in excecoes)
            DataRow(
              selected: e.id == escolhida,
              onSelectChanged: (_) => aoEscolher(e.id),
              cells: [
                DataCell(
                  Text(
                    rotuloTipoExcecao(e.tipo),
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
                DataCell(Text(e.referencia)),
                DataCell(Text(e.banco ?? '—')),
                DataCell(Text(formatarDiaHora(e.abertaEm))),
                DataCell(KixiEstadoChip(e.estado)),
              ],
            ),
        ],
      ),
    ),
  );
}

/// O painel lateral do O07: dados, cronologia e ações.
class DetalheExcecao extends ConsumerStatefulWidget {
  const DetalheExcecao({super.key, required this.id});

  final String id;

  @override
  ConsumerState<DetalheExcecao> createState() => _DetalheExcecaoState();
}

class _DetalheExcecaoState extends ConsumerState<DetalheExcecao> {
  /// Reutilizadas se o operador repetir a mesma ação depois de uma falha (RNF-11).
  String? _chaveResolver;
  String? _chaveEscalar;

  Future<void> _escalar(ExcecaoResumo e) async {
    final chave = _chaveEscalar ??= ClienteApi.novaChaveIdempotencia();
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => DialogoNotaExcecao(
        excecao: e,
        titulo: 'Escalar exceção',
        explicacao:
            'A exceção passa a "escalada" e fica com o banco responsável'
            '${e.banco == null ? '' : ' (${e.banco})'}. A nota fica na cronologia.',
        botao: 'Escalar',
        enviar: (nota, _) => ref
            .read(liquidacaoProvider)
            .escalarExcecao(e.id, nota: nota, chave: chave),
      ),
    );
    if ((ok ?? false) && mounted) {
      _chaveEscalar = null;
      _atualizar('Exceção escalada.');
    }
  }

  Future<void> _resolver(ExcecaoResumo e) async {
    final chave = _chaveResolver ??= ClienteApi.novaChaveIdempotencia();
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => DialogoNotaExcecao(
        excecao: e,
        titulo: 'Resolver sem lançar dinheiro',
        explicacao: [
          'Resolver regista o que foi feito fora da plataforma. Não lança dinheiro '
              'no razão nem credita a contribuição: só o retorno do banco o faz.',
          if (e.tipo == 'pagamento_falhado')
            'Num pagamento recusado pelo banco, gera um lote de pagamento novo, que '
                'outra pessoa tem de aprovar.',
          if (e.tipo == 'incumprimento_reportado')
            'Ao resolver, o participante volta a poder fazer novas candidaturas. '
                'Tem de ser outra pessoa, que não abriu nem escalou a exceção.',
        ].join('\n\n'),
        botao: 'Resolver sem lançar dinheiro',
        decisoes: e.tipo == 'envio_incerto' ? decisoesEnvioIncerto : null,
        enviar: (nota, decisao) => ref
            .read(liquidacaoProvider)
            .resolverExcecao(e.id, nota: nota, chave: chave, decisao: decisao),
      ),
    );
    if ((ok ?? false) && mounted) {
      _chaveResolver = null;
      _atualizar('Exceção resolvida. Nenhum movimento foi lançado.');
    }
  }

  void _atualizar(String mensagem) {
    ref
      ..invalidate(excecaoProvider(widget.id))
      ..invalidate(excecoesProvider)
      ..invalidate(painelAdminProvider);
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(mensagem)));
  }

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final detalhe = ref.watch(excecaoProvider(widget.id));
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: detalhe.when(
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (d) {
            final e = d.excecao;
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Semantics(
                        header: true,
                        child: Text(
                          rotuloTipoExcecao(e.tipo),
                          style: tema.textTheme.titleMedium,
                        ),
                      ),
                    ),
                    KixiEstadoChip(e.estado),
                  ],
                ),
                const SizedBox(height: 12),
                _Dado('Referência', e.referencia),
                _Dado('Banco responsável', e.banco ?? '—'),
                if (e.detalhe != null) _Dado('Detalhe', e.detalhe!),
                _Dado('Aberta', formatarDiaHora(e.abertaEm)),
                if (e.escaladaEm != null)
                  _Dado('Escalada', formatarDiaHora(e.escaladaEm!)),
                if (e.resolvidaEm != null)
                  _Dado(
                    'Resolvida',
                    '${formatarDiaHora(e.resolvidaEm!)}'
                        '${e.resolucaoAutomatica ? ' · automaticamente' : ''}',
                  ),
                if (d.notaResolucao != null)
                  _Dado('Nota da resolução', d.notaResolucao!),
                if (e.tipo == 'incumprimento_reportado' && e.porResolver) ...[
                  const SizedBox(height: 8),
                  const KixiCaixa(
                    tipo: KixiCaixaTipo.aviso,
                    texto:
                        'Reportado pelo banco: o participante não pode fazer novas '
                        'candidaturas até esta exceção ser resolvida.',
                  ),
                ],
                const Divider(height: 28),
                Text('Cronologia', style: tema.textTheme.labelSmall),
                const SizedBox(height: 8),
                for (final (i, ev) in d.cronologia.indexed)
                  _Evento(evento: ev, ultimo: i == d.cronologia.length - 1),
                if (e.porResolver) ...[
                  const SizedBox(height: 16),
                  Wrap(
                    spacing: 12,
                    runSpacing: 12,
                    children: [
                      if (e.estado == 'aberta')
                        OutlinedButton(
                          onPressed: () => _escalar(e),
                          child: const Text('Escalar'),
                        ),
                      FilledButton(
                        onPressed: () => _resolver(e),
                        child: const Text('Resolver sem lançar dinheiro'),
                      ),
                    ],
                  ),
                ],
              ],
            );
          },
        ),
      ),
    );
  }
}

class _Dado extends StatelessWidget {
  const _Dado(this.rotulo, this.valor);

  final String rotulo;
  final String valor;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 4),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          width: 150,
          child: Text(
            rotulo,
            style: TextStyle(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
        ),
        Expanded(
          child: Text(
            valor,
            style: const TextStyle(fontWeight: FontWeight.w600),
          ),
        ),
      ],
    ),
  );
}

class _Evento extends StatelessWidget {
  const _Evento({required this.evento, required this.ultimo});

  final EventoExcecao evento;
  final bool ultimo;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Column(
            children: [
              Icon(Icons.circle, size: 10, color: esquema.primary),
              if (!ultimo)
                Expanded(
                  child: VerticalDivider(
                    width: 10,
                    thickness: 2,
                    color: esquema.outlineVariant,
                  ),
                ),
            ],
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '${formatarDiaHora(evento.em)} · ${evento.rotulo}',
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  if (evento.nota != null)
                    Text(
                      evento.nota!,
                      style: TextStyle(
                        fontSize: 12.5,
                        color: esquema.onSurfaceVariant,
                      ),
                    ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// Escalar ou resolver: a nota é obrigatória (3 a 500 caracteres, como na API).
class DialogoNotaExcecao extends StatefulWidget {
  const DialogoNotaExcecao({
    super.key,
    required this.excecao,
    required this.titulo,
    required this.explicacao,
    required this.botao,
    required this.enviar,
    this.decisoes,
  });

  final ExcecaoResumo excecao;
  final String titulo;
  final String explicacao;
  final String botao;

  /// (valor, rótulo): uma escolha obrigatória antes de enviar (`envio_incerto`).
  final List<(String, String)>? decisoes;
  final Future<Object?> Function(String nota, String? decisao) enviar;

  @override
  State<DialogoNotaExcecao> createState() => _DialogoNotaExcecaoState();
}

class _DialogoNotaExcecaoState extends State<DialogoNotaExcecao> {
  final _nota = TextEditingController();
  bool _aEnviar = false;
  String? _erro;
  String? _decisao;

  @override
  void dispose() {
    _nota.dispose();
    super.dispose();
  }

  bool get _pronto =>
      _nota.text.trim().length >= 3 &&
      (widget.decisoes == null || _decisao != null);

  Future<void> _enviar() async {
    setState(() {
      _aEnviar = true;
      _erro = null;
    });
    try {
      await widget.enviar(_nota.text.trim(), _decisao);
      if (mounted) Navigator.pop(context, true);
    } on Object catch (e) {
      if (mounted) {
        setState(() {
          _erro = textoErroExcecao(e);
          _aEnviar = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.titulo),
    content: SizedBox(
      width: 480,
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              '${rotuloTipoExcecao(widget.excecao.tipo)} · '
              '${widget.excecao.referencia}',
              style: const TextStyle(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 12),
            KixiCaixa(tipo: KixiCaixaTipo.aviso, texto: widget.explicacao),
            if (widget.decisoes != null) ...[
              const SizedBox(height: 16),
              const Text(
                'O ficheiro chegou ao banco?',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
              RadioGroup<String>(
                groupValue: _decisao,
                onChanged: (d) => setState(() => _decisao = d),
                child: Column(
                  children: [
                    for (final (valor, rotulo) in widget.decisoes!)
                      RadioListTile<String>(
                        value: valor,
                        title: Text(rotulo),
                        dense: true,
                        contentPadding: EdgeInsets.zero,
                      ),
                  ],
                ),
              ),
            ],
            const SizedBox(height: 16),
            TextField(
              controller: _nota,
              autofocus: true,
              maxLines: 3,
              maxLength: 500,
              onChanged: (_) => setState(() {}),
              decoration: const InputDecoration(
                labelText: 'Nota',
                helperText: 'Obrigatória. Sem dados pessoais (BI, NIF, contas, telefones).',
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
        onPressed: _aEnviar ? null : () => Navigator.pop(context, false),
        child: const Text('Cancelar'),
      ),
      FilledButton(
        onPressed: _pronto && !_aEnviar ? _enviar : null,
        child: Text(widget.botao),
      ),
    ],
  );
}
