import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'codigo_pagina.dart';
import 'comum.dart';

/// Recuperar palavra-passe (RF-AUT-04). **Sem mockup**: segue o estilo do 02, e o código
/// e a nova palavra-passe vão no ecrã 03.
class RecuperarPagina extends ConsumerStatefulWidget {
  const RecuperarPagina({super.key});

  @override
  ConsumerState<RecuperarPagina> createState() => _RecuperarPaginaState();
}

class _RecuperarPaginaState extends ConsumerState<RecuperarPagina> {
  final _identificador = TextEditingController();
  bool _aCarregar = false;
  String? _erro;

  @override
  void dispose() {
    _identificador.dispose();
    super.dispose();
  }

  Future<void> _enviar() async {
    setState(() {
      _aCarregar = true;
      _erro = null;
    });
    try {
      final identificador = _identificador.text.trim();
      final desafio = await ref
          .read(autenticacaoProvider)
          .pedirRecuperacao(identificador);
      if (!mounted) return;
      await context.push(
        '/recuperar/codigo',
        extra: PedidoCodigo(
          finalidade: FinalidadeCodigo.recuperacao,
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
  Widget build(BuildContext context) => PaginaAuth(
    filhos: [
      const CabecalhoAuth(
        titulo: 'Recuperar palavra-passe',
        texto:
            'Indica o e-mail ou o telefone da tua conta. Se a conta existir, '
            'enviamos um código por SMS.',
      ),
      const SizedBox(height: 20),
      TextField(
        controller: _identificador,
        keyboardType: TextInputType.emailAddress,
        autofillHints: const [AutofillHints.username],
        onChanged: (_) => setState(() {}),
        decoration: const InputDecoration(
          labelText: 'E-mail ou telefone',
          prefixIcon: Icon(Icons.person_outline),
        ),
      ),
      if (_erro != null) ...[
        const SizedBox(height: 16),
        KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
      ],
    ],
    rodape: [
      BotaoPrincipal(
        rotulo: 'Enviar código',
        aCarregar: _aCarregar,
        aoCarregar: _identificador.text.trim().length >= 3 ? _enviar : null,
      ),
    ],
  );
}
