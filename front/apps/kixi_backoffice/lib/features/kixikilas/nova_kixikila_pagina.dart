import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'kixikilas_pagina.dart';

final _bancosProvider = FutureProvider.autoDispose<List<Banco>>(
  (ref) => ref.watch(autenticacaoProvider).bancos(),
);

/// Mockup O03 · Nova kixikila (RF-MKT-01). Fica em rascunho: só aparece no mercado quando
/// outro operador a publicar (quatro olhos, RF-MKT-02). O mockup tem "Enviar para
/// publicação", mas a secção 4 não tem esse estado intermédio (questão em aberto).
/// O dia de liquidação já não se escolhe (regra 6.2): o D0 é o dia de salários do banco
/// criador mais os dias úteis dos parâmetros.
class NovaKixikilaPagina extends ConsumerStatefulWidget {
  const NovaKixikilaPagina({super.key});

  @override
  ConsumerState<NovaKixikilaPagina> createState() => _NovaKixikilaPaginaState();
}

class _NovaKixikilaPaginaState extends ConsumerState<NovaKixikilaPagina> {
  final _contribuicao = TextEditingController();
  final _textoInicio = TextEditingController();
  final _textoPrazo = TextEditingController();
  Banco? _banco;
  NivelMercado _nivel = NivelMercado.terciario;
  // 2 a 6 como no mockup; o máximo verdadeiro vem dos parâmetros e é validado pela API.
  int _participantes = 6;
  DateTime? get _inicio => lerData(_textoInicio.text);
  DateTime? get _candidaturasAte => lerData(_textoPrazo.text);
  SimulacaoCiclo? _simulacao;
  Timer? _espera;
  bool _aCarregar = false;
  String? _erro;

  /// 422 `contribuicao_fora_da_faixa`: a faixa do nível, vinda da API.
  (int, int)? _faixa;

  @override
  void dispose() {
    _contribuicao.dispose();
    _textoInicio.dispose();
    _textoPrazo.dispose();
    _espera?.cancel();
    super.dispose();
  }

  int? get _centimos {
    final v = lerKz(_contribuicao.text);
    return v == null || v <= 0 ? null : v;
  }

  bool get _completo =>
      _banco != null &&
      _centimos != null &&
      _inicio != null &&
      _candidaturasAte != null;

  /// A pré-visualização usa as percentagens dos parâmetros (API), não as da app (regra 8).
  void _simular() {
    _espera?.cancel();
    final centimos = _centimos;
    if (centimos == null) {
      setState(() => _simulacao = null);
      return;
    }
    _espera = Timer(const Duration(milliseconds: 300), () async {
      try {
        final s = await ref
            .read(mercadoProvider)
            .simular(centimos, _participantes);
        if (mounted) setState(() => _simulacao = s);
      } on Object {
        if (mounted) setState(() => _simulacao = null);
      }
    });
  }

  Future<void> _guardar() async {
    setState(() {
      _aCarregar = true;
      _erro = null;
    });
    try {
      final k = await ref
          .read(mercadoProvider)
          .criar(
            bancoCriadorId: _banco!.id,
            nivel: _nivel,
            contribuicaoMensal: _centimos!,
            participantes: _participantes,
            dataInicio: _inicio!,
            candidaturasAte: _candidaturasAte!,
          );
      ref.invalidate(kixikilasAdminProvider);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            '${k.referencia} guardada em rascunho. Outro operador tem de a publicar.',
          ),
        ),
      );
      context.go('/kixikilas');
    } on ProblemaApi catch (e) {
      final minimo = e.inteiro('minimo');
      final maximo = e.inteiro('maximo');
      setState(() {
        if (e.codigo == 'contribuicao_fora_da_faixa' &&
            minimo != null &&
            maximo != null) {
          _faixa = (minimo, maximo);
          _erro = null;
        } else {
          _erro = textoErro(e);
        }
      });
    } on Object catch (e) {
      setState(() => _erro = textoErro(e));
    } finally {
      if (mounted) setState(() => _aCarregar = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final bancos = ref.watch(_bancosProvider);
    final largo = MediaQuery.sizeOf(context).width >= 1100;
    final formulario = Card(
      child: Padding(
        padding: const EdgeInsets.all(22),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('Definição', style: tema.textTheme.titleMedium),
            const SizedBox(height: 16),
            bancos.when(
              loading: () => const LinearProgressIndicator(),
              error: (e, _) =>
                  KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
              data: (lista) => DropdownButtonFormField<Banco>(
                initialValue: _banco,
                isExpanded: true,
                decoration: const InputDecoration(
                  labelText: 'Banco criador',
                  prefixIcon: Icon(Icons.account_balance_outlined),
                ),
                items: [
                  for (final b in lista)
                    DropdownMenuItem(
                      value: b,
                      child: Text('${b.codigo} — ${b.nome}'),
                    ),
                ],
                onChanged: (b) => setState(() => _banco = b),
              ),
            ),
            const SizedBox(height: 16),
            Text('Nível de mercado', style: tema.textTheme.labelSmall),
            const SizedBox(height: 6),
            SegmentedButton<NivelMercado>(
              segments: [
                for (final n in NivelMercado.values)
                  ButtonSegment(value: n, label: Text(n.rotulo)),
              ],
              selected: {_nivel},
              onSelectionChanged: (s) => setState(() {
                _nivel = s.single;
                _faixa = null;
              }),
            ),
            const SizedBox(height: 16),
            TextField(
              controller: _contribuicao,
              keyboardType: const TextInputType.numberWithOptions(
                decimal: true,
              ),
              onChanged: (_) {
                setState(() => _faixa = null);
                _simular();
              },
              decoration: InputDecoration(
                labelText: 'Contribuição mensal',
                suffixText: 'Kz',
                helperText: 'A faixa de cada nível vem dos parâmetros e é validada ao guardar.',
                helperMaxLines: 2,
                errorMaxLines: 2,
                errorText: _contribuicao.text.isNotEmpty && _centimos == null
                    ? 'Valor inválido'
                    : _faixa != null
                    ? 'Fora da faixa do ${_nivel.rotulo.toLowerCase()}: de '
                          '${formatarKz(_faixa!.$1)} a ${formatarKz(_faixa!.$2)}.'
                    : null,
              ),
            ),
            const SizedBox(height: 16),
            Text('Participantes', style: tema.textTheme.labelSmall),
            const SizedBox(height: 6),
            SegmentedButton<int>(
              segments: [
                for (var n = 2; n <= 6; n++)
                  ButtonSegment(value: n, label: Text('$n')),
              ],
              selected: {_participantes},
              onSelectionChanged: (s) {
                setState(() => _participantes = s.single);
                _simular();
              },
            ),
            const SizedBox(height: 16),
            Row(
              children: [
                Expanded(
                  child: CampoData(
                    rotulo: 'Data de início',
                    controlador: _textoInicio,
                    aoMudar: () => setState(() {}),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: CampoData(
                    rotulo: 'Candidaturas até',
                    controlador: _textoPrazo,
                    aoMudar: () => setState(() {}),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 16),
            const KixiCaixa(
              texto:
                  'Dia de liquidação (D0): o dia de salários do banco criador, mais '
                  'os dias úteis definidos nos parâmetros. Fins de semana e feriados '
                  'não contam.',
            ),
          ],
        ),
      ),
    );
    final lateral = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _Previsao(
          simulacao: _simulacao,
          participantes: _participantes,
          inicio: _inicio,
        ),
        const SizedBox(height: 14),
        const KixiCaixa(
          tipo: KixiCaixaTipo.aviso,
          texto:
              'Quatro olhos: depois de guardada, a kixikila só fica visível no mercado '
              'quando outro operador a publicar.',
        ),
        if (_erro != null) ...[
          const SizedBox(height: 14),
          KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
        ],
        const SizedBox(height: 16),
        FilledButton(
          onPressed: _completo && !_aCarregar ? _guardar : null,
          child: const Text('Guardar rascunho'),
        ),
      ],
    );
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: () => context.go('/kixikilas'),
            icon: const Icon(Icons.arrow_back, size: 16),
            label: const Text('Kixikilas  /  Nova kixikila'),
          ),
        ),
        const SizedBox(height: 12),
        if (largo)
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(child: formulario),
              const SizedBox(width: 20),
              SizedBox(width: 440, child: lateral),
            ],
          )
        else ...[
          formulario,
          const SizedBox(height: 16),
          lateral,
        ],
      ],
    );
  }
}

/// Data escrita como dd/mm/aaaa, com as barras automáticas.
/// Data escrita como dd/mm/aaaa (O03 e adiamento no O02).
class CampoData extends StatelessWidget {
  const CampoData({
    super.key,
    required this.rotulo,
    required this.controlador,
    required this.aoMudar,
  });

  final String rotulo;
  final TextEditingController controlador;
  final VoidCallback aoMudar;

  @override
  Widget build(BuildContext context) => TextField(
    controller: controlador,
    keyboardType: TextInputType.datetime,
    inputFormatters: [FormatoDataDigitada()],
    onChanged: (_) => aoMudar(),
    decoration: InputDecoration(
      labelText: rotulo,
      hintText: 'dd/mm/aaaa',
      prefixIcon: const Icon(Icons.calendar_today_outlined),
      errorText:
          controlador.text.length == 10 && lerData(controlador.text) == null
          ? 'Data inválida'
          : null,
    ),
  );
}

/// "Pré-visualização do ciclo" (O03).
class _Previsao extends StatelessWidget {
  const _Previsao({
    required this.simulacao,
    required this.participantes,
    required this.inicio,
  });

  final SimulacaoCiclo? simulacao;
  final int participantes;
  final DateTime? inicio;

  @override
  Widget build(BuildContext context) {
    final s = simulacao;
    Widget linha(
      String rotulo,
      String valor, {
      bool recuo = false,
      bool forte = false,
      int nivel = 1,
    }) => Padding(
      padding: EdgeInsets.only(
        left: recuo ? 14.0 * nivel : 0,
        top: 4,
        bottom: 4,
      ),
      child: Row(
        children: [
          Expanded(child: Text(rotulo)),
          const SizedBox(width: 8),
          // Flexível: o texto ampliado (RNF-17) quebra linha em vez de transbordar.
          Flexible(
            child: Text(
              valor,
              textAlign: TextAlign.right,
              style: TextStyle(
                fontWeight: forte ? FontWeight.w800 : FontWeight.w600,
                color: forte ? KixiCores.menta400 : null,
                fontSize: forte ? 18 : null,
              ),
            ),
          ),
        ],
      ),
    );
    return ClipRRect(
      borderRadius: const BorderRadius.all(Radius.circular(16)),
      child: KixiFundoMarca(
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Text(
                'PRÉ-VISUALIZAÇÃO DO CICLO',
                style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600),
              ),
              const SizedBox(height: 10),
              if (s == null)
                const Text('Indique a contribuição para ver o ciclo.')
              else ...[
                linha(
                  'Cabeça ($participantes × ${formatarKz(s.cabeca ~/ participantes)})',
                  formatarKz(s.cabeca),
                ),
                linha('Comissão', formatarKz(s.comissao)),
                linha(
                  'Kixi (IVA incluído)',
                  formatarKz(s.parteKixi),
                  recuo: true,
                ),
                linha(
                  'Receita Kixi',
                  formatarKz(s.receitaKixi),
                  recuo: true,
                  nivel: 2,
                ),
                linha('IVA', formatarKz(s.iva), recuo: true, nivel: 2),
                linha(
                  'Bancos envolvidos',
                  formatarKz(s.parteBancos),
                  recuo: true,
                ),
                const Divider(color: Colors.white24),
                linha(
                  'Beneficiário recebe',
                  formatarKz(s.liquidoBeneficiario),
                  forte: true,
                ),
                if (inicio != null)
                  linha(
                    'Duração',
                    '$participantes meses · ${formatarMesAno(inicio!, curto: true)} a '
                        '${formatarMesAno(mesDaPosicao(inicio!, participantes), curto: true)}',
                  ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
