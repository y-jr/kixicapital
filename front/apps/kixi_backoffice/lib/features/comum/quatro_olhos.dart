import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Aprovar uma proposta de outro operador com um código novo da aplicação autenticadora
/// (quatro olhos + step-up). Devolve true se aprovou.
Future<bool> aprovarComCodigo(
  BuildContext context, {
  required String titulo,
  required String texto,
  required Future<void> Function(String codigo) aprovar,
  String acao = 'Aprovar',
}) async =>
    await showDialog<bool>(
      context: context,
      builder: (_) => _DialogoCodigo(
        titulo: titulo,
        texto: texto,
        aprovar: aprovar,
        acao: acao,
      ),
    ) ??
    false;

/// Rejeitar (ou retirar, se for o autor) uma proposta, com uma nota que fica na auditoria.
Future<bool> rejeitarComNota(
  BuildContext context, {
  required String titulo,
  required String texto,
  required Future<void> Function(String nota) rejeitar,
  String acao = 'Rejeitar',
}) async =>
    await showDialog<bool>(
      context: context,
      builder: (_) => _DialogoNota(
        titulo: titulo,
        texto: texto,
        rejeitar: rejeitar,
        acao: acao,
      ),
    ) ??
    false;

class _DialogoCodigo extends StatefulWidget {
  const _DialogoCodigo({
    required this.titulo,
    required this.texto,
    required this.aprovar,
    required this.acao,
  });

  final String titulo;
  final String texto;
  final Future<void> Function(String codigo) aprovar;
  final String acao;

  @override
  State<_DialogoCodigo> createState() => _DialogoCodigoState();
}

class _DialogoCodigoState extends State<_DialogoCodigo> {
  final _codigo = TextEditingController();
  bool _aEnviar = false;
  String? _erro;

  @override
  void dispose() {
    _codigo.dispose();
    super.dispose();
  }

  bool get _pronto => RegExp(r'^\d{6,8}$').hasMatch(_codigo.text);

  Future<void> _aprovar() async {
    setState(() {
      _aEnviar = true;
      _erro = null;
    });
    try {
      await widget.aprovar(_codigo.text);
      if (mounted) Navigator.pop(context, true);
    } on Object catch (e) {
      if (mounted) {
        setState(() {
          _erro = textoErro(e);
          _aEnviar = false;
          _codigo.clear();
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.titulo),
    content: SizedBox(
      width: 480,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(widget.texto),
          const SizedBox(height: 16),
          TextField(
            controller: _codigo,
            autofocus: true,
            keyboardType: TextInputType.number,
            inputFormatters: [
              FilteringTextInputFormatter.digitsOnly,
              LengthLimitingTextInputFormatter(8),
            ],
            onChanged: (_) => setState(() {}),
            onSubmitted: (_) => _pronto && !_aEnviar ? _aprovar() : null,
            decoration: const InputDecoration(
              labelText: 'Código da aplicação autenticadora',
              prefixIcon: Icon(Icons.key_outlined),
              helperText: 'Use um código novo, não o do início de sessão.',
            ),
          ),
          if (_erro != null) ...[
            const SizedBox(height: 12),
            KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
          ],
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: _aEnviar ? null : () => Navigator.pop(context, false),
        child: const Text('Cancelar'),
      ),
      FilledButton(
        onPressed: _pronto && !_aEnviar ? _aprovar : null,
        child: Text(widget.acao),
      ),
    ],
  );
}

class _DialogoNota extends StatefulWidget {
  const _DialogoNota({
    required this.titulo,
    required this.texto,
    required this.rejeitar,
    required this.acao,
  });

  final String titulo;
  final String texto;
  final Future<void> Function(String nota) rejeitar;
  final String acao;

  @override
  State<_DialogoNota> createState() => _DialogoNotaState();
}

class _DialogoNotaState extends State<_DialogoNota> {
  final _nota = TextEditingController();
  bool _aEnviar = false;
  String? _erro;

  @override
  void dispose() {
    _nota.dispose();
    super.dispose();
  }

  bool get _pronto => _nota.text.trim().length >= 3;

  Future<void> _rejeitar() async {
    setState(() {
      _aEnviar = true;
      _erro = null;
    });
    try {
      await widget.rejeitar(_nota.text.trim());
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
      width: 480,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(widget.texto),
          const SizedBox(height: 16),
          TextField(
            controller: _nota,
            autofocus: true,
            maxLines: 3,
            maxLength: 500,
            onChanged: (_) => setState(() {}),
            decoration: const InputDecoration(
              labelText: 'Nota',
              helperText: 'Obrigatória. Fica na auditoria.',
            ),
          ),
          if (_erro != null) ...[
            const SizedBox(height: 8),
            KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
          ],
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: _aEnviar ? null : () => Navigator.pop(context, false),
        child: const Text('Cancelar'),
      ),
      FilledButton(
        style: FilledButton.styleFrom(
          backgroundColor: Theme.of(context).colorScheme.error,
        ),
        onPressed: _pronto && !_aEnviar ? _rejeitar : null,
        child: Text(widget.acao),
      ),
    ],
  );
}
