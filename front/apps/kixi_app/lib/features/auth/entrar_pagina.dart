import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'codigo_pagina.dart';
import 'comum.dart';

/// Mockup 02 · Entrar (RF-AUT-03). O 2FA é sempre pedido a seguir (mockup 03).
class EntrarPagina extends ConsumerStatefulWidget {
  const EntrarPagina({super.key, this.aviso});

  /// Mensagem de sucesso vinda de outro fluxo ("Conta criada", "Palavra-passe alterada").
  final String? aviso;

  @override
  ConsumerState<EntrarPagina> createState() => _EntrarPaginaState();
}

class _EntrarPaginaState extends ConsumerState<EntrarPagina> {
  final _identificador = TextEditingController();
  final _palavraPasse = TextEditingController();
  bool _mostrar = false;
  bool _aCarregar = false;
  String? _erro;

  @override
  void dispose() {
    _identificador.dispose();
    _palavraPasse.dispose();
    super.dispose();
  }

  bool get _preenchido =>
      _identificador.text.trim().length >= 3 && _palavraPasse.text.isNotEmpty;

  Future<void> _continuar() async {
    setState(() {
      _aCarregar = true;
      _erro = null;
    });
    try {
      final identificador = _identificador.text.trim();
      final desafio = await ref
          .read(autenticacaoProvider)
          .entrar(identificador, _palavraPasse.text);
      if (!mounted) return;
      await context.push(
        '/entrar/codigo',
        extra: PedidoCodigo(
          finalidade: FinalidadeCodigo.login,
          desafio: desafio,
          telefone: identificador.contains('@') ? null : identificador,
        ),
      );
    } on Object catch (e) {
      setState(() => _erro = textoErro(e));
    } finally {
      if (mounted) setState(() => _aCarregar = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final email = _identificador.text.contains('@');
    return PaginaAuth(
      filhos: [
        const Align(
          alignment: Alignment.centerLeft,
          child: KixiLogo(altura: 30),
        ),
        const SizedBox(height: 24),
        const CabecalhoAuth(
          titulo: 'Entrar na tua conta',
          texto: 'Usa o e-mail ou o telefone da tua conta Kixi.',
        ),
        const SizedBox(height: 20),
        if (widget.aviso != null) ...[
          KixiCaixa(texto: widget.aviso!),
          const SizedBox(height: 16),
        ],
        TextField(
          controller: _identificador,
          keyboardType: TextInputType.emailAddress,
          autofillHints: const [AutofillHints.username],
          textInputAction: TextInputAction.next,
          onChanged: (_) => setState(() {}),
          decoration: InputDecoration(
            labelText: 'E-mail ou telefone',
            prefixIcon: Icon(
              email ? Icons.mail_outline : Icons.phone_iphone_outlined,
            ),
          ),
        ),
        const SizedBox(height: 16),
        TextField(
          controller: _palavraPasse,
          obscureText: !_mostrar,
          autofillHints: const [AutofillHints.password],
          onChanged: (_) => setState(() {}),
          onSubmitted: (_) => _preenchido ? _continuar() : null,
          decoration: InputDecoration(
            labelText: 'Palavra-passe',
            prefixIcon: const Icon(Icons.lock_outline),
            suffixIcon: IconButton(
              tooltip: _mostrar
                  ? 'Esconder palavra-passe'
                  : 'Mostrar palavra-passe',
              icon: Icon(
                _mostrar
                    ? Icons.visibility_off_outlined
                    : Icons.visibility_outlined,
              ),
              onPressed: () => setState(() => _mostrar = !_mostrar),
            ),
          ),
        ),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton(
            onPressed: () => context.push('/recuperar'),
            child: const Text('Recuperar palavra-passe'),
          ),
        ),
        if (_erro != null) ...[
          KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
          const SizedBox(height: 12),
        ],
        const KixiCaixa(
          texto:
              'A seguir enviamos um código de confirmação. A autenticação de '
              'dois fatores é obrigatória.',
        ),
      ],
      rodape: [
        BotaoPrincipal(
          rotulo: 'Continuar',
          aCarregar: _aCarregar,
          aoCarregar: _preenchido ? _continuar : null,
        ),
        const SizedBox(height: 8),
        Wrap(
          alignment: WrapAlignment.center,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(
              'Ainda não tens conta?',
              style: TextStyle(color: esquema.onSurfaceVariant),
            ),
            TextButton(
              onPressed: () => context.push('/registo'),
              child: const Text('Abrir conta'),
            ),
          ],
        ),
      ],
    );
  }
}
