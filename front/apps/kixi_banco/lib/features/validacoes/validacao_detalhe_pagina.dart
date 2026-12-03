import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'validacoes_pagina.dart';

final detalheValidacaoProvider = FutureProvider.autoDispose
    .family<ValidacaoDetalhe, String>((ref, id) {
      ref.exigirSessao();
      return ref.watch(validacaoProvider).detalhe(id);
    });

const _nomesNivel = {
  'terciario': 'Terciário',
  'secundario': 'Secundário',
  'primario': 'Primário',
};

/// Mockup B04 · Validação — decisão do analista (RF-ONB-02/03, RF-BKO-01).
class ValidacaoDetalhePagina extends ConsumerWidget {
  const ValidacaoDetalhePagina({super.key, required this.id});

  final String id;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final detalhe = ref.watch(detalheValidacaoProvider(id));
    return detalhe.when(
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (e, _) => Padding(
        padding: const EdgeInsets.all(28),
        child: KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
      ),
      data: (v) => _Detalhe(validacao: v),
    );
  }
}

class _Detalhe extends StatelessWidget {
  const _Detalhe({required this.validacao});

  final ValidacaoDetalhe validacao;

  @override
  Widget build(BuildContext context) {
    final largo = MediaQuery.sizeOf(context).width >= 1100;
    final esquerda = [_PainelCliente(validacao: validacao)];
    final direita = validacao.estado == EstadoValidacao.pendente
        ? _Decisao(validacao: validacao)
        : _Decidida(validacao: validacao);
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: () => context.go('/validacoes'),
            icon: const Icon(Icons.arrow_back, size: 16),
            label: Text('Validações  /  ${validacao.cliente.nomeCompleto}'),
          ),
        ),
        const SizedBox(height: 12),
        if (largo)
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(child: Column(children: esquerda)),
              const SizedBox(width: 20),
              SizedBox(width: 460, child: direita),
            ],
          )
        else ...[
          ...esquerda,
          const SizedBox(height: 16),
          direita,
        ],
      ],
    );
  }
}

class _PainelCliente extends StatelessWidget {
  const _PainelCliente({required this.validacao});

  final ValidacaoDetalhe validacao;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final c = validacao.cliente;
    final dados = <(String, String)>[
      ('Bilhete de identidade', c.bilheteIdentidade),
      if (c.nif != null) ('NIF', c.nif!),
      if (c.dataNascimento != null)
        ('Data de nascimento', formatarData(c.dataNascimento!)),
      ('Conta indicada', c.numeroConta),
    ];
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(22),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              c.nomeCompleto,
              style: tema.textTheme.titleLarge?.copyWith(fontSize: 20),
            ),
            Text(
              'Pedido a ${formatarData(validacao.pedidoEm)} · prazo até '
              '${formatarData(validacao.prazoDecisao)}',
              style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
            ),
            const SizedBox(height: 18),
            for (final (rotulo, valor) in dados)
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(
                      width: 190,
                      child: Text(
                        rotulo,
                        style: TextStyle(
                          color: tema.colorScheme.onSurfaceVariant,
                        ),
                      ),
                    ),
                    Expanded(
                      child: SelectableText(
                        valor,
                        style: const TextStyle(
                          fontWeight: FontWeight.w700,
                          fontFeatures: [FontFeature.tabularFigures()],
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            const SizedBox(height: 6),
            KixiCaixa(
              tipo: KixiCaixaTipo.aviso,
              texto: c.completos
                  ? 'Dados completos visíveis só para o seu banco. Este acesso fica '
                        'registado na auditoria.'
                  : 'Pedido já decidido: os dados aparecem mascarados.',
            ),
          ],
        ),
      ),
    );
  }
}

class _Decisao extends ConsumerStatefulWidget {
  const _Decisao({required this.validacao});

  final ValidacaoDetalhe validacao;

  @override
  ConsumerState<_Decisao> createState() => _DecisaoState();
}

class _DecisaoState extends ConsumerState<_Decisao> {
  final _salario = TextEditingController();
  bool _titularidade = false;
  bool _credito = false;
  bool _aCarregar = false;
  String? _erro;

  @override
  void dispose() {
    _salario.dispose();
    super.dispose();
  }

  int? get _centimos {
    final valor = lerKz(_salario.text);
    return valor == null || valor <= 0 ? null : valor;
  }

  bool get _podeAprovar => _centimos != null && _titularidade && _credito;

  Future<void> _decidir(Future<void> Function() pedido, String feito) async {
    setState(() {
      _aCarregar = true;
      _erro = null;
    });
    try {
      await pedido();
      ref.invalidate(filaValidacoesProvider);
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(feito)));
      context.go('/validacoes');
    } on Object catch (e) {
      setState(() => _erro = textoErro(e));
    } finally {
      if (mounted) setState(() => _aCarregar = false);
    }
  }

  Future<void> _rejeitar() async {
    final motivo = await showDialog<String>(
      context: context,
      builder: (_) => const _DialogoRejeicao(),
    );
    if (motivo == null) return;
    final servico = ref.read(validacaoProvider);
    await _decidir(
      () => servico.rejeitar(widget.validacao.id, motivo),
      'Validação rejeitada. O cliente vê o motivo na app.',
    );
  }

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final v = widget.validacao;
    final revalidar = _mesesDepois(DateTime.now(), v.validadeMeses);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(22),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('Decisão', style: tema.textTheme.titleMedium),
            const SizedBox(height: 12),
            Text(
              'Verificações no core bancário',
              style: tema.textTheme.labelSmall,
            ),
            CheckboxListTile(
              value: _titularidade,
              onChanged: (s) => setState(() => _titularidade = s ?? false),
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              title: const Text('Titular da conta corresponde ao BI'),
            ),
            CheckboxListTile(
              value: _credito,
              onChanged: (s) => setState(() => _credito = s ?? false),
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              title: const Text('Sem incumprimentos registados'),
            ),
            const SizedBox(height: 8),
            TextField(
              controller: _salario,
              keyboardType: const TextInputType.numberWithOptions(
                decimal: true,
              ),
              onChanged: (_) => setState(() {}),
              decoration: InputDecoration(
                labelText: 'Salário mensal líquido validado',
                suffixText: 'Kz',
                helperText: 'Valor em Kz, como 850.000,00.',
                errorText: _salario.text.isNotEmpty && _centimos == null
                    ? 'Valor inválido'
                    : null,
              ),
            ),
            const SizedBox(height: 14),
            _Capacidade(salario: _centimos, limites: v.limitesPorNivel),
            const SizedBox(height: 14),
            InputDecorator(
              decoration: const InputDecoration(
                labelText: 'Revalidar em',
                prefixIcon: Icon(Icons.calendar_today_outlined),
              ),
              child: Text(formatarData(revalidar)),
            ),
            if (_erro != null) ...[
              const SizedBox(height: 14),
              KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
            ],
            const SizedBox(height: 20),
            FilledButton.icon(
              onPressed: _podeAprovar && !_aCarregar
                  ? () {
                      final servico = ref.read(validacaoProvider);
                      _decidir(
                        () => servico.aprovar(
                          v.id,
                          salarioCentimos: _centimos!,
                          titularidadeConfirmada: _titularidade,
                          creditoRegular: _credito,
                        ),
                        'Cliente aprovado.',
                      );
                    }
                  : null,
              icon: const Icon(Icons.check),
              label: const Text('Aprovar cliente'),
            ),
            const SizedBox(height: 10),
            OutlinedButton(
              onPressed: _aCarregar ? null : _rejeitar,
              style: OutlinedButton.styleFrom(
                foregroundColor: tema.colorScheme.error,
                side: BorderSide(color: tema.colorScheme.error, width: 1.5),
              ),
              child: const Text('Rejeitar'),
            ),
          ],
        ),
      ),
    );
  }
}

DateTime _mesesDepois(DateTime data, int meses) {
  final mes = data.month - 1 + meses;
  final ano = data.year + mes ~/ 12;
  final destino = mes % 12 + 1;
  final ultimoDia = DateTime(ano, destino + 1, 0).day;
  return DateTime(ano, destino, data.day > ultimoDia ? ultimoDia : data.day);
}

/// Cartão "Capacidade resultante" (B04): limite do nível × salário (regra 6.3). As
/// percentagens vêm da API (parâmetros), não estão escritas na app (regra 8).
class _Capacidade extends StatelessWidget {
  const _Capacidade({required this.salario, required this.limites});

  final int? salario;
  final Map<String, String> limites;

  @override
  Widget build(BuildContext context) {
    final niveis = [
      for (final n in const ['terciario', 'secundario', 'primario'])
        if (limites.containsKey(n)) n,
    ];
    return ClipRRect(
      borderRadius: const BorderRadius.all(Radius.circular(16)),
      child: KixiFundoMarca(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'CAPACIDADE RESULTANTE',
                style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600),
              ),
              const SizedBox(height: 8),
              for (final n in niveis)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 4),
                  child: Row(
                    children: [
                      Expanded(
                        child: Text(
                          '${_nomesNivel[n] ?? n} · ${_percentagem(limites[n]!)}',
                        ),
                      ),
                      Text(
                        salario == null
                            ? '—'
                            : formatarKz(
                                aplicarPercentagem(salario!, limites[n]!),
                              ),
                        style: const TextStyle(
                          color: KixiCores.menta400,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ],
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }

  /// "0.30" -> "30%", sem double.
  static String _percentagem(String taxa) {
    final partes = taxa.split('.');
    final decimais = (partes.length > 1 ? partes[1] : '').padRight(2, '0');
    final inteiro = int.parse('${partes[0]}${decimais.substring(0, 2)}');
    final resto = decimais.substring(2).replaceAll(RegExp(r'0+$'), '');
    return resto.isEmpty ? '$inteiro%' : '$inteiro,$resto%';
  }
}

class _DialogoRejeicao extends StatefulWidget {
  const _DialogoRejeicao();

  @override
  State<_DialogoRejeicao> createState() => _DialogoRejeicaoState();
}

class _DialogoRejeicaoState extends State<_DialogoRejeicao> {
  final _motivo = TextEditingController();

  @override
  void dispose() {
    _motivo.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Rejeitar validação'),
    content: SizedBox(
      width: 420,
      child: TextField(
        controller: _motivo,
        autofocus: true,
        maxLength: 500,
        maxLines: 3,
        onChanged: (_) => setState(() {}),
        decoration: const InputDecoration(
          labelText: 'Motivo',
          helperText: 'O cliente vê este motivo na app. Sem dados pessoais.',
          helperMaxLines: 2,
        ),
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.of(context).pop(),
        child: const Text('Cancelar'),
      ),
      FilledButton(
        style: FilledButton.styleFrom(
          backgroundColor: Theme.of(context).colorScheme.error,
        ),
        onPressed: _motivo.text.trim().isEmpty
            ? null
            : () => Navigator.of(context).pop(_motivo.text.trim()),
        child: const Text('Rejeitar'),
      ),
    ],
  );
}

/// Pedido já decidido: resumo e revalidação (RF-ONB-04).
class _Decidida extends ConsumerStatefulWidget {
  const _Decidida({required this.validacao});

  final ValidacaoDetalhe validacao;

  @override
  ConsumerState<_Decidida> createState() => _DecididaState();
}

class _DecididaState extends ConsumerState<_Decidida> {
  String? _erro;

  Future<void> _revalidar() async {
    try {
      await ref.read(validacaoProvider).pedirRevalidacao(widget.validacao.id);
      ref.invalidate(filaValidacoesProvider);
      if (!mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('Nova validação pedida.')));
      context.go('/validacoes');
    } on Object catch (e) {
      setState(() => _erro = textoErro(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final v = widget.validacao;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(22),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    'Decisão',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
                KixiEstadoChip(v.estado.name),
              ],
            ),
            const SizedBox(height: 12),
            if (v.salarioValidado != null)
              Text('Salário validado: ${formatarKz(v.salarioValidado!)}'),
            if (v.motivo != null) Text('Motivo: ${v.motivo}'),
            if (v.decididoEm != null)
              Text('Decidida a ${formatarData(v.decididoEm!)}'),
            if (v.expiraEm != null)
              Text('Válida até ${formatarData(v.expiraEm!)}'),
            if (_erro != null) ...[
              const SizedBox(height: 12),
              KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
            ],
            const SizedBox(height: 16),
            OutlinedButton.icon(
              onPressed: _revalidar,
              icon: const Icon(Icons.refresh),
              label: const Text('Pedir revalidação'),
            ),
          ],
        ),
      ),
    );
  }
}
