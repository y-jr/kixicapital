import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import '../comum/quatro_olhos.dart';

/// Operadores e bancos (RF-BKO-07, RF-BKO-03). **Sem mockup**: segue o O10. Um Operador
/// Kixi propõe (criar, desativar, reativar, mudar papel, repor acesso; criar ou alterar um
/// banco) e outro aprova com um código da aplicação autenticadora. Criar, promover ou
/// reativar uma conta da Kixi aprova-o o Compliance (revisão A2); fora disso, só consulta.
/// O operador criado recebe por e-mail um convite de uso único (24 h).
final operadoresProvider = FutureProvider.autoDispose<List<OperadorResumo>>(
  (ref) => ref.watch(administracaoProvider).operadores(),
);

final bancosAdminProvider = FutureProvider.autoDispose<List<BancoResumo>>(
  (ref) => ref.watch(administracaoProvider).bancos(),
);

final propostasAdminProvider = FutureProvider.autoDispose<List<PropostaAdmin>>(
  (ref) => ref.watch(administracaoProvider).propostas(),
);

void recarregarAdministracao(WidgetRef ref) => ref
  ..invalidate(operadoresProvider)
  ..invalidate(bancosAdminProvider)
  ..invalidate(propostasAdminProvider);

const rotulosPapel = {
  'banco_analista': 'Analista do banco',
  'banco_supervisor': 'Supervisor do banco',
  'kixi_operador': 'Operador Kixi',
  'kixi_financeiro': 'Financeiro Kixi',
  'kixi_compliance': 'Compliance Kixi',
};

const papeisBanco = {'banco_analista', 'banco_supervisor'};

String descreverProposta(PropostaAdmin p) {
  final alvo = p.alvo ?? '';
  return switch (p.tipo) {
    'criar_operador' =>
      'Criar operador ${p.dados['nome_operador']} '
          '(${rotulosPapel[p.dados['papel']] ?? p.dados['papel']})',
    'desativar_operador' => 'Desativar $alvo',
    'reativar_operador' => 'Reativar $alvo (novo convite)',
    'mudar_papel_operador' =>
      'Mudar o papel de $alvo para '
          '${rotulosPapel[p.dados['papel']] ?? p.dados['papel']}',
    'repor_acesso_operador' => 'Repor o acesso de $alvo (novo convite)',
    'criar_banco' => 'Criar banco ${p.dados['codigo']} · ${p.dados['nome']}',
    'alterar_banco' => 'Alterar banco $alvo',
    _ => p.tipo,
  };
}

class AdministracaoPagina extends ConsumerWidget {
  const AdministracaoPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final pendentes = ref
        .watch(propostasAdminProvider)
        .value
        ?.where((p) => p.estado == 'pendente')
        .length;
    return DefaultTabController(
      length: 3,
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Semantics(
              header: true,
              child: Text(
                'Operadores e bancos',
                style: tema.textTheme.headlineSmall,
              ),
            ),
            const SizedBox(height: 4),
            Text(
              'Cada alteração é proposta por um Operador Kixi e aprovada por outro.',
              style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
            ),
            const SizedBox(height: 16),
            TabBar(
              isScrollable: true,
              tabAlignment: TabAlignment.start,
              tabs: [
                const Tab(text: 'Operadores'),
                const Tab(text: 'Bancos'),
                Tab(
                  text: pendentes == null || pendentes == 0
                      ? 'Propostas'
                      : 'Propostas ($pendentes)',
                ),
              ],
            ),
            const SizedBox(height: 16),
            const Expanded(
              child: TabBarView(
                children: [_Operadores(), _Bancos(), _Propostas()],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

bool _podePropor(WidgetRef ref) =>
    ref.watch(utilizadorAtualProvider).value?.papel == Papel.kixiOperador;

Widget _assincrono<T>(AsyncValue<T> valor, Widget Function(T) f) =>
    switch (valor) {
      AsyncData(:final value) => f(value),
      AsyncError(:final error) => Align(
        alignment: Alignment.topLeft,
        child: KixiCaixa(texto: textoErro(error), tipo: KixiCaixaTipo.erro),
      ),
      _ => const Center(child: CircularProgressIndicator()),
    };

Future<void> _proporSimples(
  BuildContext context,
  WidgetRef ref, {
  required String titulo,
  required String tipo,
  required String alvoId,
  String texto = '',
}) async {
  final feito = await showDialog<bool>(
    context: context,
    builder: (_) => DialogoProposta(
      titulo: titulo,
      texto: texto,
      enviar: (motivo) => ref
          .read(administracaoProvider)
          .propor(tipo: tipo, alvoId: alvoId, motivo: motivo),
    ),
  );
  if ((feito ?? false) && context.mounted) {
    recarregarAdministracao(ref);
    _avisarProposta(context);
  }
}

void _avisarProposta(BuildContext context) => ScaffoldMessenger.of(context)
    .showSnackBar(
      const SnackBar(
        content: Text('Proposta registada. Fica à espera de aprovação.'),
      ),
    );

class _Operadores extends ConsumerWidget {
  const _Operadores();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final propor = _podePropor(ref);
    final eu = ref.watch(utilizadorAtualProvider).value?.id;
    return _assincrono(
      ref.watch(operadoresProvider),
      (operadores) => ListView(
        children: [
          if (propor)
            Align(
              alignment: Alignment.centerRight,
              child: FilledButton.icon(
                icon: const Icon(Icons.person_add_alt_outlined),
                label: const Text('Convidar operador'),
                onPressed: () async {
                  final bancos = await ref.read(bancosAdminProvider.future);
                  if (!context.mounted) return;
                  final feito = await showDialog<bool>(
                    context: context,
                    builder: (_) => DialogoNovoOperador(bancos: bancos),
                  );
                  if ((feito ?? false) && context.mounted) {
                    recarregarAdministracao(ref);
                    _avisarProposta(context);
                  }
                },
              ),
            ),
          const SizedBox(height: 8),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: DataTable(
              columns: [
                const DataColumn(label: Text('Nome')),
                const DataColumn(label: Text('E-mail')),
                const DataColumn(label: Text('Papel')),
                const DataColumn(label: Text('Banco')),
                const DataColumn(label: Text('Estado')),
                if (propor) const DataColumn(label: Text('')),
              ],
              rows: [
                for (final o in operadores)
                  DataRow(
                    cells: [
                      DataCell(Text(o.nome)),
                      DataCell(Text(o.email)),
                      DataCell(Text(rotulosPapel[o.papel] ?? o.papel)),
                      DataCell(Text(o.banco ?? 'Kixi')),
                      DataCell(
                        Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            KixiEstadoChip(o.estado),
                            if (o.conviteExpiraEm != null)
                              Padding(
                                padding: const EdgeInsets.only(left: 8),
                                child: Text(
                                  'convite até ${formatarDiaHora(o.conviteExpiraEm!.toLocal())}',
                                ),
                              ),
                          ],
                        ),
                      ),
                      if (propor)
                        DataCell(
                          o.id == eu
                              ? const Text('(a sua conta)')
                              : _AcoesOperador(operador: o),
                        ),
                    ],
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _AcoesOperador extends ConsumerWidget {
  const _AcoesOperador({required this.operador});

  final OperadorResumo operador;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final o = operador;
    return PopupMenuButton<String>(
      tooltip: 'Propor alteração',
      icon: const Icon(Icons.more_vert),
      onSelected: (acao) async {
        switch (acao) {
          case 'papel':
            final feito = await showDialog<bool>(
              context: context,
              builder: (_) => DialogoMudarPapel(operador: o),
            );
            if ((feito ?? false) && context.mounted) {
              recarregarAdministracao(ref);
              _avisarProposta(context);
            }
          case 'repor':
            await _proporSimples(
              context,
              ref,
              titulo: 'Repor o acesso de ${o.nome}',
              texto:
                  'Depois de aprovado, a palavra-passe e a aplicação autenticadora '
                  'deixam de servir, as sessões terminam e segue um convite novo '
                  'por e-mail.',
              tipo: 'repor_acesso_operador',
              alvoId: o.id,
            );
          case 'desativar':
            await _proporSimples(
              context,
              ref,
              titulo: 'Desativar ${o.nome}',
              texto:
                  'Depois de aprovado, deixa de entrar e as sessões abertas '
                  'terminam.',
              tipo: 'desativar_operador',
              alvoId: o.id,
            );
          case 'reativar':
            await _proporSimples(
              context,
              ref,
              titulo: 'Reativar ${o.nome}',
              texto:
                  'Depois de aprovado, volta com credenciais novas: segue um convite '
                  'por e-mail para definir a palavra-passe e a aplicação autenticadora.',
              tipo: 'reativar_operador',
              alvoId: o.id,
            );
        }
      },
      itemBuilder: (_) => [
        if (o.estado != 'inativo') ...[
          const PopupMenuItem(value: 'papel', child: Text('Mudar papel')),
          const PopupMenuItem(value: 'repor', child: Text('Repor acesso')),
          const PopupMenuItem(value: 'desativar', child: Text('Desativar')),
        ] else
          const PopupMenuItem(value: 'reativar', child: Text('Reativar')),
      ],
    );
  }
}

class _Bancos extends ConsumerWidget {
  const _Bancos();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final propor = _podePropor(ref);
    Future<void> editar(BancoResumo? banco) async {
      final feito = await showDialog<bool>(
        context: context,
        builder: (_) => DialogoBanco(banco: banco),
      );
      if ((feito ?? false) && context.mounted) {
        recarregarAdministracao(ref);
        _avisarProposta(context);
      }
    }

    return _assincrono(
      ref.watch(bancosAdminProvider),
      (bancos) => ListView(
        children: [
          if (propor)
            Align(
              alignment: Alignment.centerRight,
              child: FilledButton.icon(
                icon: const Icon(Icons.add_business_outlined),
                label: const Text('Novo banco'),
                onPressed: () => editar(null),
              ),
            ),
          const SizedBox(height: 8),
          const KixiCaixa(
            texto:
                'Um banco novo também precisa da conta de destino e da ligação no '
                'gateway bancário, configuradas pela equipa técnica.',
            tipo: KixiCaixaTipo.info,
          ),
          const SizedBox(height: 8),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: DataTable(
              columns: [
                const DataColumn(label: Text('Código')),
                const DataColumn(label: Text('Nome')),
                const DataColumn(label: Text('Dia de salários')),
                const DataColumn(label: Text('Custódia FLG')),
                const DataColumn(label: Text('Estado')),
                if (propor) const DataColumn(label: Text('')),
              ],
              rows: [
                for (final b in bancos)
                  DataRow(
                    cells: [
                      DataCell(
                        Text(
                          b.codigo,
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                      ),
                      DataCell(Text(b.nome)),
                      DataCell(Text('${b.diaProcessamentoSalarios}')),
                      DataCell(Text(b.custodiaFlg ? 'Sim' : 'Não')),
                      DataCell(Text(b.ativo ? 'Ativo' : 'Inativo')),
                      if (propor)
                        DataCell(
                          IconButton(
                            tooltip: 'Propor alteração',
                            icon: const Icon(Icons.edit_outlined),
                            onPressed: () => editar(b),
                          ),
                        ),
                    ],
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _Propostas extends ConsumerWidget {
  const _Propostas();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final propor = _podePropor(ref);
    final compliance =
        ref.watch(utilizadorAtualProvider).value?.papel == Papel.kixiCompliance;
    final eu = ref.watch(utilizadorAtualProvider).value?.id;
    final servico = ref.read(administracaoProvider);
    final suave = TextStyle(
      color: Theme.of(context).colorScheme.onSurfaceVariant,
    );
    return _assincrono(
      ref.watch(propostasAdminProvider),
      (propostas) => propostas.isEmpty
          ? const Align(
              alignment: Alignment.topLeft,
              child: KixiCaixa(
                texto: 'Ainda não há propostas.',
                tipo: KixiCaixaTipo.info,
              ),
            )
          : ListView.separated(
              itemCount: propostas.length,
              separatorBuilder: (_, _) => const SizedBox(height: 12),
              itemBuilder: (context, i) {
                final p = propostas[i];
                final autor = p.propostoPor.id == eu;
                final pendente = p.estado == 'pendente';
                final descricao = descreverProposta(p);
                // Quem decide: o Compliance as contas Kixi; outro Operador o resto.
                final decide = propor || (compliance && p.exigeCompliance);
                final aprova =
                    !autor &&
                    p.alvoId != eu &&
                    (p.exigeCompliance ? compliance : propor);
                return Card(
                  margin: EdgeInsets.zero,
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                descricao,
                                style: Theme.of(context).textTheme.titleSmall,
                              ),
                            ),
                            KixiEstadoChip(p.estado),
                          ],
                        ),
                        Text(
                          'Proposta por ${p.propostoPor.nome ?? '—'} a '
                          '${formatarDiaHora(p.criadoEm.toLocal())}'
                          '${p.decididoPor == null ? '' : ' · decidida por '
                                    '${p.decididoPor!.nome ?? '—'}'}',
                          style: suave,
                        ),
                        const SizedBox(height: 8),
                        Text('Motivo: ${p.motivo}'),
                        if (p.notaDecisao != null)
                          Text('Nota: ${p.notaDecisao}'),
                        if (pendente && p.exigeCompliance)
                          Padding(
                            padding: const EdgeInsets.only(top: 4),
                            child: Text(
                              'Conta da Kixi: aprova-a o Compliance.',
                              style: suave,
                            ),
                          ),
                        if (pendente && decide) ...[
                          const SizedBox(height: 12),
                          Row(
                            mainAxisAlignment: MainAxisAlignment.end,
                            children: [
                              OutlinedButton(
                                onPressed: () async {
                                  final feito = await rejeitarComNota(
                                    context,
                                    titulo: autor
                                        ? 'Retirar a proposta'
                                        : 'Rejeitar a proposta',
                                    texto: descricao,
                                    acao: autor ? 'Retirar' : 'Rejeitar',
                                    rejeitar: (nota) =>
                                        servico.rejeitar(p.id, nota),
                                  );
                                  if (feito) recarregarAdministracao(ref);
                                },
                                child: Text(autor ? 'Retirar' : 'Rejeitar'),
                              ),
                              const SizedBox(width: 12),
                              FilledButton(
                                onPressed: !aprova
                                    ? null
                                    : () async {
                                        final feito = await aprovarComCodigo(
                                          context,
                                          titulo: 'Aprovar a proposta',
                                          texto: descricao,
                                          aprovar: (codigo) =>
                                              servico.aprovar(p.id, codigo),
                                        );
                                        if (feito) recarregarAdministracao(ref);
                                      },
                                child: const Text('Aprovar'),
                              ),
                            ],
                          ),
                          if (autor)
                            Padding(
                              padding: const EdgeInsets.only(top: 8),
                              child: Text(
                                'Foi quem propôs: a aprovação tem de ser de outro '
                                'operador.',
                                style: suave,
                                textAlign: TextAlign.end,
                              ),
                            ),
                        ],
                      ],
                    ),
                  ),
                );
              },
            ),
    );
  }
}

/// Base dos diálogos de proposta: os campos próprios, o motivo e o envio.
class DialogoProposta extends StatefulWidget {
  const DialogoProposta({
    super.key,
    required this.titulo,
    required this.enviar,
    this.texto = '',
    this.campos = const [],
    this.pronto = true,
  });

  final String titulo;
  final String texto;
  final List<Widget> campos;
  final bool pronto;
  final Future<void> Function(String motivo) enviar;

  @override
  State<DialogoProposta> createState() => _DialogoPropostaState();
}

class _DialogoPropostaState extends State<DialogoProposta> {
  final _motivo = TextEditingController();
  bool _aEnviar = false;
  String? _erro;

  @override
  void dispose() {
    _motivo.dispose();
    super.dispose();
  }

  Future<void> _enviar() async {
    setState(() {
      _aEnviar = true;
      _erro = null;
    });
    try {
      await widget.enviar(_motivo.text.trim());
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
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.titulo),
    content: SizedBox(
      width: 520,
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (widget.texto.isNotEmpty) ...[
              Text(widget.texto),
              const SizedBox(height: 16),
            ],
            ...widget.campos,
            TextField(
              controller: _motivo,
              maxLines: 2,
              maxLength: 500,
              onChanged: (_) => setState(() {}),
              decoration: const InputDecoration(
                labelText: 'Motivo',
                helperText:
                    'Obrigatório. O 2.º operador lê-o antes de aprovar.',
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
        onPressed: widget.pronto && _motivo.text.trim().length >= 3 && !_aEnviar
            ? _enviar
            : null,
        child: const Text('Propor'),
      ),
    ],
  );
}

class DialogoNovoOperador extends ConsumerStatefulWidget {
  const DialogoNovoOperador({super.key, required this.bancos});

  final List<BancoResumo> bancos;

  @override
  ConsumerState<DialogoNovoOperador> createState() =>
      _DialogoNovoOperadorState();
}

class _DialogoNovoOperadorState extends ConsumerState<DialogoNovoOperador> {
  final _nome = TextEditingController();
  final _email = TextEditingController();
  String _papel = 'banco_analista';
  String? _bancoId;

  @override
  void dispose() {
    _nome.dispose();
    _email.dispose();
    super.dispose();
  }

  bool get _doBanco => papeisBanco.contains(_papel);

  bool get _pronto =>
      _nome.text.trim().length >= 2 &&
      RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(_email.text.trim()) &&
      (!_doBanco || _bancoId != null);

  @override
  Widget build(BuildContext context) => DialogoProposta(
    titulo: 'Convidar operador',
    texto:
        'Depois de aprovado por outro operador, segue por e-mail um convite de uso '
        'único: o operador escolhe a palavra-passe e configura a aplicação '
        'autenticadora.',
    pronto: _pronto,
    campos: [
      TextField(
        controller: _nome,
        onChanged: (_) => setState(() {}),
        decoration: const InputDecoration(labelText: 'Nome'),
      ),
      const SizedBox(height: 12),
      TextField(
        controller: _email,
        keyboardType: TextInputType.emailAddress,
        onChanged: (_) => setState(() {}),
        decoration: const InputDecoration(labelText: 'E-mail institucional'),
      ),
      const SizedBox(height: 12),
      DropdownButtonFormField<String>(
        isExpanded: true,
        initialValue: _papel,
        decoration: const InputDecoration(labelText: 'Papel'),
        items: [
          for (final MapEntry(key: v, value: r) in rotulosPapel.entries)
            DropdownMenuItem(value: v, child: Text(r)),
        ],
        onChanged: (v) => setState(() {
          _papel = v!;
          if (!_doBanco) _bancoId = null;
        }),
      ),
      if (_doBanco) ...[
        const SizedBox(height: 12),
        DropdownButtonFormField<String>(
          isExpanded: true,
          initialValue: _bancoId,
          decoration: const InputDecoration(labelText: 'Banco'),
          items: [
            for (final b in widget.bancos.where((b) => b.ativo))
              DropdownMenuItem(
                value: b.id,
                child: Text('${b.codigo} · ${b.nome}'),
              ),
          ],
          onChanged: (v) => setState(() => _bancoId = v),
        ),
      ],
      const SizedBox(height: 12),
    ],
    enviar: (motivo) => ref
        .read(administracaoProvider)
        .propor(
          tipo: 'criar_operador',
          dados: {
            'nome_operador': _nome.text.trim(),
            'email': _email.text.trim(),
            'papel': _papel,
            'banco_id': _bancoId,
          },
          motivo: motivo,
        ),
  );
}

class DialogoMudarPapel extends ConsumerStatefulWidget {
  const DialogoMudarPapel({super.key, required this.operador});

  final OperadorResumo operador;

  @override
  ConsumerState<DialogoMudarPapel> createState() => _DialogoMudarPapelState();
}

class _DialogoMudarPapelState extends ConsumerState<DialogoMudarPapel> {
  late String _papel = widget.operador.papel;

  /// Um operador de banco continua no seu banco; um da Kixi continua na Kixi.
  Map<String, String> get _possiveis => {
    for (final e in rotulosPapel.entries)
      if (papeisBanco.contains(e.key) ==
          papeisBanco.contains(widget.operador.papel))
        e.key: e.value,
  };

  @override
  Widget build(BuildContext context) => DialogoProposta(
    titulo: 'Mudar o papel de ${widget.operador.nome}',
    texto: 'Depois de aprovado, as sessões abertas terminam.',
    pronto: _papel != widget.operador.papel,
    campos: [
      DropdownButtonFormField<String>(
        isExpanded: true,
        initialValue: _papel,
        decoration: const InputDecoration(labelText: 'Papel novo'),
        items: [
          for (final MapEntry(key: v, value: r) in _possiveis.entries)
            DropdownMenuItem(value: v, child: Text(r)),
        ],
        onChanged: (v) => setState(() => _papel = v!),
      ),
      const SizedBox(height: 12),
    ],
    enviar: (motivo) => ref
        .read(administracaoProvider)
        .propor(
          tipo: 'mudar_papel_operador',
          alvoId: widget.operador.id,
          dados: {'papel': _papel},
          motivo: motivo,
        ),
  );
}

class DialogoBanco extends ConsumerStatefulWidget {
  const DialogoBanco({super.key, this.banco});

  /// null: banco novo.
  final BancoResumo? banco;

  @override
  ConsumerState<DialogoBanco> createState() => _DialogoBancoState();
}

class _DialogoBancoState extends ConsumerState<DialogoBanco> {
  late final _codigo = TextEditingController(text: widget.banco?.codigo);
  late final _nome = TextEditingController(text: widget.banco?.nome);
  late final _dia = TextEditingController(
    text: widget.banco?.diaProcessamentoSalarios.toString(),
  );
  late bool _custodia = widget.banco?.custodiaFlg ?? false;
  late bool _ativo = widget.banco?.ativo ?? true;

  @override
  void dispose() {
    _codigo.dispose();
    _nome.dispose();
    _dia.dispose();
    super.dispose();
  }

  Map<String, Object?> get _dados => {
    'codigo': _codigo.text.trim().toUpperCase(),
    'nome': _nome.text.trim(),
    'dia_processamento_salarios': int.tryParse(_dia.text) ?? 0,
    'custodia_flg': _custodia,
    'ativo': _ativo,
  };

  bool get _pronto {
    final dia = int.tryParse(_dia.text) ?? 0;
    final valido =
        RegExp(r'^[A-Z0-9]{2,10}$')
            .hasMatch(_codigo.text.trim().toUpperCase()) &&
        _nome.text.trim().length >= 2 &&
        dia >= 1 &&
        dia <= 31;
    final b = widget.banco;
    final mudou = b == null || _dados.toString() != b.paraDados().toString();
    return valido && mudou;
  }

  @override
  Widget build(BuildContext context) {
    final novo = widget.banco == null;
    return DialogoProposta(
      titulo: novo ? 'Novo banco' : 'Alterar ${widget.banco!.codigo}',
      pronto: _pronto,
      campos: [
        TextField(
          controller: _codigo,
          enabled: novo,
          textCapitalization: TextCapitalization.characters,
          inputFormatters: [
            FilteringTextInputFormatter.allow(RegExp('[A-Za-z0-9]')),
            LengthLimitingTextInputFormatter(10),
          ],
          onChanged: (_) => setState(() {}),
          decoration: InputDecoration(
            labelText: 'Código',
            helperText: novo ? 'Não muda depois de criado.' : null,
          ),
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _nome,
          onChanged: (_) => setState(() {}),
          decoration: const InputDecoration(labelText: 'Nome'),
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _dia,
          keyboardType: TextInputType.number,
          inputFormatters: [
            FilteringTextInputFormatter.digitsOnly,
            LengthLimitingTextInputFormatter(2),
          ],
          onChanged: (_) => setState(() {}),
          decoration: const InputDecoration(
            labelText: 'Dia de processamento de salários',
            helperText:
                'De 1 a 31. Define o D0 das kixikilas criadas pelo banco.',
          ),
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Banco de custódia da conta FLG'),
          subtitle: const Text('Só um banco ativo pode ter a custódia.'),
          value: _custodia,
          onChanged: (v) => setState(() => _custodia = v),
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Ativo'),
          value: _ativo,
          onChanged: (v) => setState(() => _ativo = v),
        ),
        const SizedBox(height: 12),
      ],
      enviar: (motivo) => ref
          .read(administracaoProvider)
          .propor(
            tipo: novo ? 'criar_banco' : 'alterar_banco',
            alvoId: widget.banco?.id,
            dados: _dados,
            motivo: motivo,
          ),
    );
  }
}
