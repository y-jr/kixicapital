import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'codigo_pagina.dart';
import 'comum.dart';

/// Versão dos Termos aceite no registo (mockup 05, "Termos (v1.0)"). A confirmar: ainda
/// não há Termos nem Política de Privacidade publicados.
const versaoTermos = '1.0';

final bancosProvider = FutureProvider.autoDispose<List<Banco>>(
  (ref) => ref.watch(autenticacaoProvider).bancos(),
);

/// Campos do passo 1 (mockup 04): um erro da API nestes campos volta a esse passo.
const _camposPasso1 = {
  'nome_completo',
  'data_nascimento',
  'bilhete_identidade',
  'nif',
  'telefone',
  'email',
};
const _codigosPasso1 = {'telefone_invalido', 'bi_invalido', 'idade_minima'};

/// Mockups 04 e 05 · Abrir conta (RF-AUT-01, RF-AUT-06). Um só pedido no fim do passo 2.
/// BI, NIF e n.º de conta não ficam no dicionário do teclado (sugestões desligadas).
class RegistoPagina extends ConsumerStatefulWidget {
  const RegistoPagina({super.key});

  @override
  ConsumerState<RegistoPagina> createState() => _RegistoPaginaState();
}

class _RegistoPaginaState extends ConsumerState<RegistoPagina> {
  final _formPasso1 = GlobalKey<FormState>();
  final _nome = TextEditingController();
  final _nascimento = TextEditingController();
  final _telefone = TextEditingController();
  final _bi = TextEditingController();
  final _nif = TextEditingController();
  final _email = TextEditingController();
  final _conta = TextEditingController();
  final _palavraPasse = TextEditingController();
  int _passo = 1;
  Banco? _banco;
  bool _partilha = false;
  bool _debito = false;
  bool _termos = false;
  bool _aCarregar = false;
  String? _erro;

  @override
  void dispose() {
    for (final c in [
      _nome,
      _nascimento,
      _telefone,
      _bi,
      _nif,
      _email,
      _conta,
      _palavraPasse,
    ]) {
      c.dispose();
    }
    super.dispose();
  }

  /// "14/03/1991" -> DateTime, ou null.
  static DateTime? lerData(String texto) {
    final partes = RegExp(r'^(\d{2})/(\d{2})/(\d{4})$')
        .firstMatch(texto.trim());
    if (partes == null) return null;
    final dia = int.parse(partes[1]!);
    final mes = int.parse(partes[2]!);
    final ano = int.parse(partes[3]!);
    final data = DateTime(ano, mes, dia);
    return data.day == dia && data.month == mes ? data : null;
  }

  bool get _passo2Completo =>
      _banco != null &&
      _conta.text.trim().isNotEmpty &&
      _palavraPasse.text.isNotEmpty &&
      _partilha &&
      _debito &&
      _termos;

  void _continuar() {
    if (_formPasso1.currentState!.validate()) {
      setState(() {
        _passo = 2;
        _erro = null;
      });
    }
  }

  Future<void> _criarConta() async {
    setState(() {
      _aCarregar = true;
      _erro = null;
    });
    final dados = DadosRegisto(
      nomeCompleto: _nome.text.trim(),
      dataNascimento: lerData(_nascimento.text)!,
      bilheteIdentidade: _bi.text.trim(),
      nif: _nif.text.trim(),
      telefone: _telefone.text.trim(),
      email: _email.text.trim(),
      bancoId: _banco!.id,
      numeroConta: _conta.text.trim(),
      palavraPasse: _palavraPasse.text,
      termosVersao: versaoTermos,
      aceitaPartilhaComBanco: _partilha,
      aceitaDebitoAutorizado: _debito,
    );
    try {
      final desafio = await ref.read(autenticacaoProvider).registar(dados);
      if (!mounted) return;
      context.go(
        '/registo/codigo',
        extra: PedidoCodigo(
          finalidade: FinalidadeCodigo.registo,
          desafio: desafio,
          telefone: dados.telefone,
        ),
      );
    } on ProblemaApi catch (e) {
      final doPasso1 =
          _codigosPasso1.contains(e.codigo) ||
          e.campos.any(_camposPasso1.contains);
      setState(() {
        _erro = textoErro(e);
        if (doPasso1) _passo = 1;
      });
    } on Object catch (e) {
      setState(() => _erro = textoErro(e));
    } finally {
      if (mounted) setState(() => _aCarregar = false);
    }
  }

  String? _obrigatorio(String? valor) =>
      (valor ?? '').trim().isEmpty ? 'Campo obrigatório' : null;

  @override
  Widget build(BuildContext context) {
    final erro = _erro == null
        ? const <Widget>[]
        : [
            const SizedBox(height: 16),
            KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
          ];
    return PaginaAuth(
      titulo: 'Abrir conta',
      aoVoltar: _passo == 2
          ? () => setState(() => _passo = 1)
          : () => context.canPop() ? context.pop() : context.go('/'),
      acaoTopo: Text(
        '$_passo de 2',
        style: Theme.of(context).textTheme.bodySmall
            ?.copyWith(fontWeight: FontWeight.w700),
      ),
      filhos: [
        KixiPassos(atual: _passo, total: 2),
        const SizedBox(height: 18),
        if (_passo == 1) _passo1() else _passo2(),
        ...erro,
      ],
      rodape: [
        if (_passo == 1)
          FilledButton(onPressed: _continuar, child: const Text('Continuar'))
        else
          BotaoPrincipal(
            rotulo: 'Criar conta',
            aCarregar: _aCarregar,
            aoCarregar: _passo2Completo ? _criarConta : null,
          ),
      ],
    );
  }

  Widget _titulo(String texto) => Padding(
    padding: const EdgeInsets.only(bottom: 14),
    child: Semantics(
      header: true,
      child: Text(texto, style: Theme.of(context).textTheme.titleMedium),
    ),
  );

  Widget _passo1() => Form(
    key: _formPasso1,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _titulo('Os teus dados'),
        TextFormField(
          controller: _nome,
          autofillHints: const [AutofillHints.name],
          textCapitalization: TextCapitalization.words,
          decoration: const InputDecoration(labelText: 'Nome completo'),
          validator: _obrigatorio,
        ),
        const SizedBox(height: 14),
        // Mockup 04: data e telefone na mesma linha.
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: TextFormField(
                controller: _nascimento,
                keyboardType: TextInputType.datetime,
                autofillHints: const [AutofillHints.birthday],
                inputFormatters: [_FormatoData()],
                decoration: const InputDecoration(
                  labelText: 'Data de nascimento',
                  hintText: 'dd/mm/aaaa',
                  errorMaxLines: 2,
                ),
                validator: (v) => lerData(v ?? '') == null
                    ? 'Indica a data como dd/mm/aaaa'
                    : null,
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: TextFormField(
                controller: _telefone,
                keyboardType: TextInputType.phone,
                autofillHints: const [AutofillHints.telephoneNumber],
                decoration: const InputDecoration(
                  labelText: 'Telefone',
                  hintText: '923 555 121',
                  errorMaxLines: 2,
                ),
                validator: (v) =>
                    RegExp(r'^(\+?244)?9\d{8}$')
                        .hasMatch((v ?? '').replaceAll(RegExp(r'[\s().-]'), ''))
                    ? null
                    : 'Indica um número de telemóvel angolano',
              ),
            ),
          ],
        ),
        const SizedBox(height: 14),
        TextFormField(
          controller: _bi,
          enableSuggestions: false,
          autocorrect: false,
          enableIMEPersonalizedLearning: false,
          textCapitalization: TextCapitalization.characters,
          decoration: const InputDecoration(
            labelText: 'Bilhete de identidade',
            helperText:
                'Como aparece no BI. Só o teu banco vê o número completo.',
            helperMaxLines: 2,
          ),
          validator: (v) =>
              RegExp(r'^\d{9}[A-Za-z]{2}\d{3}$')
                  .hasMatch((v ?? '').replaceAll(' ', ''))
              ? null
              : 'O número do BI não é válido',
        ),
        const SizedBox(height: 14),
        TextFormField(
          controller: _nif,
          enableSuggestions: false,
          autocorrect: false,
          enableIMEPersonalizedLearning: false,
          decoration: const InputDecoration(
            labelText: 'NIF',
            hintText: 'Número de identificação fiscal',
          ),
          validator: _obrigatorio,
        ),
        const SizedBox(height: 14),
        TextFormField(
          controller: _email,
          keyboardType: TextInputType.emailAddress,
          autofillHints: const [AutofillHints.email],
          decoration: const InputDecoration(labelText: 'E-mail'),
          validator: (v) =>
              RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch((v ?? '').trim())
              ? null
              : 'Indica um e-mail válido',
        ),
      ],
    ),
  );

  Widget _passo2() {
    final bancos = ref.watch(bancosProvider);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _titulo('Banco e consentimentos'),
        bancos.when(
          data: (lista) => DropdownButtonFormField<Banco>(
            initialValue: _banco,
            isExpanded: true,
            decoration: const InputDecoration(
              labelText: 'Banco da conta-salário',
              prefixIcon: Icon(Icons.account_balance_outlined),
            ),
            items: [
              for (final b in lista)
                DropdownMenuItem(value: b, child: Text(b.nome)),
            ],
            onChanged: (b) => setState(() => _banco = b),
          ),
          loading: () => const LinearProgressIndicator(),
          error: (e, _) => KixiCaixa(
            texto: 'Não foi possível carregar os bancos. ${textoErro(e)}',
            tipo: KixiCaixaTipo.erro,
          ),
        ),
        const SizedBox(height: 14),
        TextField(
          controller: _conta,
          enableSuggestions: false,
          autocorrect: false,
          enableIMEPersonalizedLearning: false,
          keyboardType: TextInputType.number,
          onChanged: (_) => setState(() {}),
          decoration: const InputDecoration(labelText: 'N.º da conta'),
        ),
        const SizedBox(height: 14),
        KixiCaixa(
          texto:
              'O ${_banco?.codigo ?? 'teu banco'} confirma a titularidade da conta e '
              'o teu salário. Não te pedimos extratos nem recibos.',
        ),
        const SizedBox(height: 8),
        _Consentimento(
          valor: _partilha,
          aoMudar: (v) => setState(() => _partilha = v),
          texto:
              'Autorizo a partilha dos meus dados com o '
              '${_banco?.codigo ?? 'meu banco'} para validação.',
        ),
        _Consentimento(
          valor: _debito,
          aoMudar: (v) => setState(() => _debito = v),
          texto:
              'Autorizo o débito das contribuições das kixikilas em que eu '
              'participar.',
        ),
        _Consentimento(
          valor: _termos,
          aoMudar: (v) => setState(() => _termos = v),
          texto:
              'Aceito os Termos (v$versaoTermos) e a Política de Privacidade.',
        ),
        const SizedBox(height: 8),
        TextField(
          controller: _palavraPasse,
          obscureText: true,
          autofillHints: const [AutofillHints.newPassword],
          onChanged: (_) => setState(() {}),
          decoration: const InputDecoration(
            labelText: 'Palavra-passe',
            // O mockup diz 8; o backend pede 12 (ASVS L2) até a equipa decidir.
            helperText: 'Usa uma frase longa, com pelo menos 12 caracteres.',
            helperMaxLines: 2,
          ),
        ),
      ],
    );
  }
}

class _Consentimento extends StatelessWidget {
  const _Consentimento({
    required this.valor,
    required this.aoMudar,
    required this.texto,
  });

  final bool valor;
  final ValueChanged<bool> aoMudar;
  final String texto;

  @override
  Widget build(BuildContext context) => CheckboxListTile(
    value: valor,
    onChanged: (v) => aoMudar(v ?? false),
    controlAffinity: ListTileControlAffinity.leading,
    contentPadding: EdgeInsets.zero,
    title: Text(texto, style: const TextStyle(fontSize: 14)),
  );
}

/// Insere as barras da data enquanto se escreve: 14031991 -> 14/03/1991.
class _FormatoData extends TextInputFormatter {
  @override
  TextEditingValue formatEditUpdate(
    TextEditingValue antes,
    TextEditingValue depois,
  ) {
    final digitos = depois.text.replaceAll(RegExp(r'\D'), '');
    final buffer = StringBuffer();
    for (var i = 0; i < digitos.length && i < 8; i++) {
      if (i == 2 || i == 4) buffer.write('/');
      buffer.write(digitos[i]);
    }
    final texto = buffer.toString();
    return TextEditingValue(
      text: texto,
      selection: TextSelection.collapsed(offset: texto.length),
    );
  }
}
