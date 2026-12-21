import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import '../comum/quatro_olhos.dart';

/// O10 · Parâmetros versionados (RF-BKO-03). Um Operador Kixi propõe uma versão nova de um
/// grupo (financeiros ou limites de cobrança) com data de entrada em vigor e justificação;
/// outro Operador Kixi aprova com um código da aplicação autenticadora (quatro olhos).
/// Autenticação e segurança ficam no código; a taxa anual só muda com nova versão do texto
/// do mandato (a API recusa).
final estadoParametrosProvider = FutureProvider.autoDispose<EstadoParametros>(
  (ref) => ref.watch(administracaoProvider).parametros(),
);

enum TipoCampo {
  percentagem,
  inteiro,
  kz,
  percentagemPorNivel,
  faixaKzPorNivel,
  kzPorNivel,
  booleano,
}

typedef CampoParametro = ({String rotulo, TipoCampo tipo, String? ajuda});

const gruposParametros = {
  'financeiros': 'Financeiros e limites',
  'liquidacao': 'Limites de cobrança',
};

/// Rótulos e tipos dos campos editáveis (`CAMPOS_EDITAVEIS` em `parametros/domain.py`).
const camposParametros = <String, CampoParametro>{
  'comissao_sobre_cabeca': (
    rotulo: 'Comissão sobre a cabeça',
    tipo: TipoCampo.percentagem,
    ajuda: 'IVA incluído.',
  ),
  'parte_kixi_da_comissao': (
    rotulo: 'Parte Kixi da comissão',
    tipo: TipoCampo.percentagem,
    ajuda: 'O resto vai para os bancos.',
  ),
  'max_participantes': (
    rotulo: 'Máximo de participantes',
    tipo: TipoCampo.inteiro,
    ajuda: null,
  ),
  'min_participantes': (
    rotulo: 'Mínimo de participantes',
    tipo: TipoCampo.inteiro,
    ajuda: null,
  ),
  'taxa_anual': (
    rotulo: 'Taxa anual por utilizador',
    tipo: TipoCampo.kz,
    ajuda: 'Só muda com uma versão nova do texto do mandato.',
  ),
  'prazo_resposta_banco_dias_uteis': (
    rotulo: 'Prazo de resposta do banco (dias úteis)',
    tipo: TipoCampo.inteiro,
    ajuda: null,
  ),
  'dias_antes_instrucao': (
    rotulo: 'Instrução antes de D0 (dias úteis)',
    tipo: TipoCampo.inteiro,
    ajuda: null,
  ),
  'dias_uteis_apos_salario': (
    rotulo: 'D0 depois do dia de salários (dias úteis)',
    tipo: TipoCampo.inteiro,
    ajuda: null,
  ),
  'candidaturas_por_hora': (
    rotulo: 'Candidaturas e desistências por hora',
    tipo: TipoCampo.inteiro,
    ajuda: 'Por participante.',
  ),
  'limite_por_nivel': (
    rotulo: 'Limite do salário por nível',
    tipo: TipoCampo.percentagemPorNivel,
    ajuda: null,
  ),
  'faixas_contribuicao': (
    rotulo: 'Faixa da contribuição por nível',
    tipo: TipoCampo.faixaKzPorNivel,
    ajuda: 'Os dois extremos incluídos, sem sobreposição.',
  ),
  'salario_minimo_por_nivel': (
    rotulo: 'Salário mínimo por nível',
    tipo: TipoCampo.kzPorNivel,
    ajuda: 'Vazio: sem mínimo.',
  ),
  'iva_taxa': (rotulo: 'Taxa de IVA', tipo: TipoCampo.percentagem, ajuda: null),
  'iva_sobre_parte_bancos': (
    rotulo: 'IVA sobre a parte dos bancos',
    tipo: TipoCampo.booleano,
    ajuda: null,
  ),
  'cobranca_max_por_lote': (
    rotulo: 'Lote de cobrança sem aprovação até',
    tipo: TipoCampo.kz,
    ajuda: 'Acima, o lote fica por aprovar.',
  ),
  'cobranca_max_diaria_por_banco': (
    rotulo: 'Cobranças por dia e banco sem aprovação até',
    tipo: TipoCampo.kz,
    ajuda: 'Acima, o lote fica por aprovar.',
  ),
};

const niveis = {
  'terciario': 'Terciário',
  'secundario': 'Secundário',
  'primario': 'Primário',
};

String rotuloCampo(String campo) => camposParametros[campo]?.rotulo ?? campo;

/// O valor como se mostra (sem `double`: percentagens e Kz vêm em texto ou cêntimos).
String formatarValorParametro(
  String campo,
  Object? valor, {
  String separador = ' · ',
}) {
  final tipo = camposParametros[campo]?.tipo;
  if (valor == null) return '—';
  String porNivel(String Function(Object? v) f, {String vazio = '—'}) {
    final mapa = valor as Map;
    if (mapa.isEmpty) return vazio;
    return [
      for (final MapEntry(key: n, value: rotulo) in niveis.entries)
        if (mapa.containsKey(n)) '$rotulo ${f(mapa[n])}',
    ].join(separador);
  }

  return switch (tipo) {
    TipoCampo.percentagem => formatarPercentagem(valor as String),
    TipoCampo.inteiro => formatarInteiro(valor as int),
    TipoCampo.kz => formatarKz(valor as int),
    TipoCampo.percentagemPorNivel => porNivel(
      (v) => formatarPercentagem(v! as String),
    ),
    TipoCampo.faixaKzPorNivel => porNivel((v) {
      final [a, b] = v! as List<dynamic>;
      return '${formatarKz(a as int)} a ${formatarKz(b as int)}';
    }),
    TipoCampo.kzPorNivel => porNivel(
      (v) => formatarKz(v! as int),
      vazio: 'Sem mínimo',
    ),
    TipoCampo.booleano => valor == true ? 'Sim' : 'Não',
    null => jsonEncode(valor),
  };
}

class ParametrosPagina extends ConsumerWidget {
  const ParametrosPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final estado = ref.watch(estadoParametrosProvider);
    final tema = Theme.of(context);
    return ListView(
      padding: const EdgeInsets.all(24),
      children: [
        Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Semantics(
                    header: true,
                    child: Text(
                      'Parâmetros',
                      style: tema.textTheme.headlineSmall,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    'Cada versão entra em vigor na data aprovada. Kixikilas já criadas '
                    'mantêm a versão com que foram criadas.',
                    style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
                  ),
                ],
              ),
            ),
            if (estado.hasValue)
              OutlinedButton.icon(
                icon: const Icon(Icons.add),
                label: const Text('Propor nova versão'),
                onPressed: () async {
                  final proposta = await showDialog<bool>(
                    context: context,
                    builder: (_) =>
                        DialogoProporParametros(estado: estado.requireValue),
                  );
                  if (proposta ?? false) {
                    ref.invalidate(estadoParametrosProvider);
                  }
                },
              ),
          ],
        ),
        const SizedBox(height: 24),
        switch (estado) {
          AsyncData(:final value) => _Conteudo(value),
          AsyncError(:final error) => KixiCaixa(
            texto: textoErro(error),
            tipo: KixiCaixaTipo.erro,
          ),
          _ => const Center(child: CircularProgressIndicator()),
        },
      ],
    );
  }
}

class _Conteudo extends StatelessWidget {
  const _Conteudo(this.estado);

  final EstadoParametros estado;

  @override
  Widget build(BuildContext context) {
    final tabelas = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final grupo in gruposParametros.keys)
          if (estado.emVigor[grupo] case final versao?) ...[
            _TabelaGrupo(versao: versao, campos: estado.campos[grupo] ?? []),
            for (final agendada in estado.agendadas.where(
              (a) => a.chave == grupo,
            ))
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: KixiCaixa(
                  texto:
                      'v${agendada.versao} aprovada: entra em vigor a '
                      '${formatarData(agendada.vigenteDesde!)}.',
                  tipo: KixiCaixaTipo.info,
                ),
              ),
            const SizedBox(height: 24),
          ],
      ],
    );
    final propostas = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (estado.propostas.isEmpty)
          const KixiCaixa(
            texto: 'Sem propostas por aprovar.',
            tipo: KixiCaixaTipo.info,
          ),
        for (final p in estado.propostas) ...[
          CartaoPropostaParametros(proposta: p),
          const SizedBox(height: 16),
        ],
      ],
    );
    return LayoutBuilder(
      builder: (context, limites) => limites.maxWidth >= 1100
          ? Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(child: tabelas),
                const SizedBox(width: 24),
                SizedBox(width: 440, child: propostas),
              ],
            )
          : Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [propostas, const SizedBox(height: 24), tabelas],
            ),
    );
  }
}

class _TabelaGrupo extends StatelessWidget {
  const _TabelaGrupo({required this.versao, required this.campos});

  final VersaoParametros versao;
  final List<String> campos;

  static Widget _celula(Widget filho) => Padding(
    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 12),
    child: filho,
  );

  @override
  Widget build(BuildContext context) {
    final desde = versao.vigenteDesde == null
        ? 'valor inicial'
        : 'em vigor desde ${formatarData(versao.vigenteDesde!)}';
    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              gruposParametros[versao.chave] ?? versao.chave,
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: 8),
            Table(
              columnWidths: const {
                0: FlexColumnWidth(2),
                1: FlexColumnWidth(3),
              },
              defaultVerticalAlignment: TableCellVerticalAlignment.middle,
              border: TableBorder(
                horizontalInside: BorderSide(
                  color: Theme.of(context).colorScheme.outlineVariant,
                ),
              ),
              children: [
                TableRow(
                  children: [
                    _celula(
                      const Text(
                        'Parâmetro',
                        style: TextStyle(fontWeight: FontWeight.w700),
                      ),
                    ),
                    _celula(
                      Text(
                        'v${versao.versao} · $desde',
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                    ),
                  ],
                ),
                for (final campo in campos)
                  TableRow(
                    children: [
                      _celula(
                        Text(
                          rotuloCampo(campo),
                          style: const TextStyle(fontWeight: FontWeight.w600),
                        ),
                      ),
                      _celula(
                        Text(
                          formatarValorParametro(
                            campo,
                            versao.valores[campo],
                            separador: '\n',
                          ),
                        ),
                      ),
                    ],
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// O painel lateral do O10: o que a proposta muda, a justificação e as ações.
class CartaoPropostaParametros extends ConsumerWidget {
  const CartaoPropostaParametros({super.key, required this.proposta});

  final PropostaParametros proposta;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final v = proposta.versao;
    final tema = Theme.of(context);
    final suave = TextStyle(color: tema.colorScheme.onSurfaceVariant);
    final eu = ref.watch(utilizadorAtualProvider).value?.id;
    final autor = v.propostoPor?.id == eu;
    final servico = ref.read(administracaoProvider);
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
                    'Proposta v${v.versao} · ${gruposParametros[v.chave] ?? v.chave}',
                    style: tema.textTheme.titleSmall,
                  ),
                ),
                const KixiEstadoChip('pendente'),
              ],
            ),
            Text(
              'Proposta por ${v.propostoPor?.nome ?? '—'} a '
              '${formatarData(proposta.criadoEm.toLocal())} · entra em vigor a '
              '${formatarData(v.vigenteDesde!)}',
              style: suave,
            ),
            const SizedBox(height: 12),
            for (final a in proposta.alteracoes)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      rotuloCampo(a.campo),
                      style: const TextStyle(fontWeight: FontWeight.w600),
                    ),
                    Wrap(
                      crossAxisAlignment: WrapCrossAlignment.center,
                      spacing: 8,
                      children: [
                        Text(
                          formatarValorParametro(a.campo, a.atual),
                          style: TextStyle(
                            color: tema.colorScheme.error,
                            decoration: TextDecoration.lineThrough,
                          ),
                        ),
                        const Icon(Icons.arrow_forward, size: 16),
                        Text(
                          formatarValorParametro(a.campo, a.proposto),
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            const SizedBox(height: 4),
            Text('Justificação', style: tema.textTheme.labelLarge),
            Text(v.justificacao),
            const SizedBox(height: 12),
            KixiCaixa(
              texto: autor
                  ? 'Foi o operador que propôs: a aprovação tem de ser de outro.'
                  : 'Kixikilas já criadas mantêm a versão que tinham.',
              tipo: KixiCaixaTipo.info,
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: () async {
                      final feito = await rejeitarComNota(
                        context,
                        titulo: autor
                            ? 'Retirar a proposta v${v.versao}'
                            : 'Rejeitar a proposta v${v.versao}',
                        texto:
                            'A proposta deixa de existir; fica na auditoria.',
                        acao: autor ? 'Retirar' : 'Rejeitar',
                        rejeitar: (nota) =>
                            servico.rejeitarParametros(v.id!, nota),
                      );
                      if (feito) ref.invalidate(estadoParametrosProvider);
                    },
                    child: Text(autor ? 'Retirar' : 'Rejeitar'),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: FilledButton(
                    onPressed: autor
                        ? null
                        : () async {
                            final feito = await aprovarComCodigo(
                              context,
                              titulo: 'Aprovar a v${v.versao}',
                              texto:
                                  'Entra em vigor a ${formatarData(v.vigenteDesde!)}.',
                              acao: 'Aprovar v${v.versao}',
                              aprovar: (codigo) =>
                                  servico.aprovarParametros(v.id!, codigo),
                            );
                            if (feito) ref.invalidate(estadoParametrosProvider);
                          },
                    child: Text('Aprovar v${v.versao}'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// Editor da versão nova: parte dos valores em vigor e envia só os campos que mudam.
class DialogoProporParametros extends ConsumerStatefulWidget {
  const DialogoProporParametros({super.key, required this.estado});

  final EstadoParametros estado;

  @override
  ConsumerState<DialogoProporParametros> createState() =>
      _DialogoProporParametrosState();
}

class _DialogoProporParametrosState
    extends ConsumerState<DialogoProporParametros> {
  String _grupo = 'financeiros';
  final _texto = <String, TextEditingController>{};
  final _booleanos = <String, bool>{};
  final _justificacao = TextEditingController();
  late DateTime _vigenteDesde = _amanha();
  bool _aEnviar = false;
  String? _erro;

  static DateTime _amanha() {
    final h = DateTime.now();
    return DateTime(h.year, h.month, h.day + 1);
  }

  @override
  void initState() {
    super.initState();
    _preencher();
  }

  @override
  void dispose() {
    for (final c in _texto.values) {
      c.dispose();
    }
    _justificacao.dispose();
    super.dispose();
  }

  Map<String, Object?> get _atuais =>
      widget.estado.emVigor[_grupo]?.valores ?? const {};

  List<String> get _campos => widget.estado.campos[_grupo] ?? const [];

  TextEditingController _c(String chave) =>
      _texto.putIfAbsent(chave, TextEditingController.new);

  static String _kzTexto(Object? centimos) =>
      centimos == null ? '' : formatarKz(centimos as int).replaceAll(' Kz', '');

  static String _pctTexto(Object? fracao) => fracao == null
      ? ''
      : formatarPercentagem(fracao as String).replaceAll('%', '');

  void _preencher() {
    for (final campo in _campos) {
      final valor = _atuais[campo];
      switch (camposParametros[campo]?.tipo) {
        case TipoCampo.percentagem:
          _c(campo).text = _pctTexto(valor);
        case TipoCampo.inteiro:
          _c(campo).text = '$valor';
        case TipoCampo.kz:
          _c(campo).text = _kzTexto(valor);
        case TipoCampo.percentagemPorNivel:
          for (final n in niveis.keys) {
            _c('$campo.$n').text = _pctTexto((valor as Map?)?[n]);
          }
        case TipoCampo.faixaKzPorNivel:
          for (final n in niveis.keys) {
            final faixa = (valor as Map?)?[n] as List<dynamic>?;
            _c('$campo.$n.0').text = _kzTexto(faixa?[0]);
            _c('$campo.$n.1').text = _kzTexto(faixa?[1]);
          }
        case TipoCampo.kzPorNivel:
          for (final n in niveis.keys) {
            _c('$campo.$n').text = _kzTexto((valor as Map?)?[n]);
          }
        case TipoCampo.booleano:
          _booleanos[campo] = valor == true;
        case null:
          break;
      }
    }
  }

  /// O valor do formulário em JSON da API; lança [FormatException] com o rótulo do campo.
  Object? _ler(String campo) {
    final rotulo = rotuloCampo(campo);
    T obrigatorio<T>(T? v) =>
        v ?? (throw FormatException('$rotulo: valor inválido.'));
    switch (camposParametros[campo]!.tipo) {
      case TipoCampo.percentagem:
        return obrigatorio(lerPercentagem(_c(campo).text));
      case TipoCampo.inteiro:
        return obrigatorio(int.tryParse(_c(campo).text.trim()));
      case TipoCampo.kz:
        return obrigatorio(lerKz(_c(campo).text));
      case TipoCampo.percentagemPorNivel:
        return {
          for (final n in niveis.keys)
            n: obrigatorio(lerPercentagem(_c('$campo.$n').text)),
        };
      case TipoCampo.faixaKzPorNivel:
        return {
          for (final n in niveis.keys)
            n: [
              obrigatorio(lerKz(_c('$campo.$n.0').text)),
              obrigatorio(lerKz(_c('$campo.$n.1').text)),
            ],
        };
      case TipoCampo.kzPorNivel:
        return {
          for (final n in niveis.keys)
            if (_c('$campo.$n').text.trim().isNotEmpty)
              n: obrigatorio(lerKz(_c('$campo.$n').text)),
        };
      case TipoCampo.booleano:
        return _booleanos[campo] ?? false;
    }
  }

  /// Só os campos que mudam ("0.7" e "0.70" são o mesmo valor).
  Map<String, Object?> _alterados() => {
    for (final campo in _campos)
      if (_ler(campo) case final novo
          when formatarValorParametro(campo, novo) !=
              formatarValorParametro(campo, _atuais[campo]))
        campo: novo,
  };

  Future<void> _propor() async {
    setState(() {
      _aEnviar = true;
      _erro = null;
    });
    try {
      final valores = _alterados();
      if (valores.isEmpty) {
        throw const FormatException('Não alterou nenhum valor.');
      }
      await ref
          .read(administracaoProvider)
          .proporParametros(
            chave: _grupo,
            valores: valores,
            vigenteDesde: _vigenteDesde,
            justificacao: _justificacao.text.trim(),
          );
      if (mounted) Navigator.pop(context, true);
    } on FormatException catch (e) {
      setState(() {
        _erro = e.message;
        _aEnviar = false;
      });
    } on Object catch (e) {
      if (mounted) {
        setState(() {
          _erro = textoErro(e);
          _aEnviar = false;
        });
      }
    }
  }

  Widget _campoTexto(
    String chave,
    String rotulo, {
    String? sufixo,
    String? ajuda,
    bool inteiro = false,
  }) => TextField(
    controller: _c(chave),
    keyboardType: const TextInputType.numberWithOptions(decimal: true),
    inputFormatters: [
      if (inteiro)
        FilteringTextInputFormatter.digitsOnly
      else
        FilteringTextInputFormatter.allow(RegExp(r'[\d.,]')),
    ],
    decoration: InputDecoration(
      labelText: rotulo,
      suffixText: sufixo,
      helperText: ajuda,
      isDense: true,
    ),
  );

  Widget _editor(String campo) {
    final meta = camposParametros[campo]!;
    final r = meta.rotulo;
    Widget porNivel(Widget Function(String n, String rotulo) f) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(r, style: const TextStyle(fontWeight: FontWeight.w600)),
        if (meta.ajuda != null)
          Text(
            meta.ajuda!,
            style: TextStyle(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
        const SizedBox(height: 8),
        for (final MapEntry(key: n, value: rn) in niveis.entries)
          Padding(padding: const EdgeInsets.only(bottom: 8), child: f(n, rn)),
      ],
    );
    return switch (meta.tipo) {
      TipoCampo.percentagem => _campoTexto(
        campo,
        r,
        sufixo: '%',
        ajuda: meta.ajuda,
      ),
      TipoCampo.inteiro => _campoTexto(
        campo,
        r,
        ajuda: meta.ajuda,
        inteiro: true,
      ),
      TipoCampo.kz => _campoTexto(campo, r, sufixo: 'Kz', ajuda: meta.ajuda),
      TipoCampo.percentagemPorNivel => porNivel(
        (n, rn) => _campoTexto('$campo.$n', rn, sufixo: '%'),
      ),
      TipoCampo.kzPorNivel => porNivel(
        (n, rn) => _campoTexto('$campo.$n', rn, sufixo: 'Kz'),
      ),
      TipoCampo.faixaKzPorNivel => porNivel(
        (n, rn) => Row(
          children: [
            Expanded(
              child: _campoTexto('$campo.$n.0', '$rn · de', sufixo: 'Kz'),
            ),
            const SizedBox(width: 12),
            Expanded(child: _campoTexto('$campo.$n.1', 'até', sufixo: 'Kz')),
          ],
        ),
      ),
      TipoCampo.booleano => SwitchListTile(
        contentPadding: EdgeInsets.zero,
        title: Text(r),
        value: _booleanos[campo] ?? false,
        onChanged: (v) => setState(() => _booleanos[campo] = v),
      ),
    };
  }

  @override
  Widget build(BuildContext context) {
    final atual = widget.estado.emVigor[_grupo];
    return AlertDialog(
      title: const Text('Propor nova versão'),
      content: SizedBox(
        width: 620,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              SegmentedButton<String>(
                segments: [
                  for (final MapEntry(key: g, value: rotulo)
                      in gruposParametros.entries)
                    ButtonSegment(value: g, label: Text(rotulo)),
                ],
                selected: {_grupo},
                onSelectionChanged: (s) => setState(() {
                  _grupo = s.single;
                  _preencher();
                }),
              ),
              const SizedBox(height: 8),
              Text(
                'Parte da v${atual?.versao ?? 1} em vigor. Só se enviam os valores '
                'que mudar.',
                style: TextStyle(
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: 16),
              for (final campo in _campos)
                if (camposParametros.containsKey(campo))
                  Padding(
                    padding: const EdgeInsets.only(bottom: 16),
                    child: _editor(campo),
                  ),
              const Divider(),
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.event_outlined),
                title: const Text('Entra em vigor a'),
                subtitle: Text(formatarData(_vigenteDesde)),
                trailing: TextButton(
                  child: const Text('Mudar'),
                  onPressed: () async {
                    final escolhida = await showDatePicker(
                      context: context,
                      initialDate: _vigenteDesde,
                      firstDate: _amanha(),
                      lastDate: _amanha().add(const Duration(days: 365)),
                    );
                    if (escolhida != null) {
                      setState(() => _vigenteDesde = escolhida);
                    }
                  },
                ),
              ),
              TextField(
                controller: _justificacao,
                maxLines: 3,
                maxLength: 500,
                onChanged: (_) => setState(() {}),
                decoration: const InputDecoration(
                  labelText: 'Justificação',
                  helperText:
                      'Obrigatória. O 2.º operador lê-a antes de aprovar.',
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
          onPressed: _justificacao.text.trim().length >= 3 && !_aEnviar
              ? _propor
              : null,
          child: const Text('Propor'),
        ),
      ],
    );
  }
}
