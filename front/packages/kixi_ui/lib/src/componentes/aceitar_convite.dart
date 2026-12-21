import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'caixa.dart';
import 'logo.dart';

/// O que o convite mostra antes de aceitar.
class KixiConviteVisto {
  const KixiConviteVisto({
    required this.nome,
    required this.email,
    required this.chave,
  });

  final String nome;
  final String email;

  /// O segredo TOTP (base32), para a aplicação autenticadora.
  final String chave;
}

/// Aceitar o convite de operador (RF-BKO-07). **Sem mockup**: segue o B01. Partilhado pelo
/// Portal do Banco e pelo Backoffice. Mostra a chave para a aplicação autenticadora, pede a
/// palavra-passe (duas vezes) e um código da aplicação, que prova que ficou configurada.
class KixiAceitarConvite extends StatefulWidget {
  const KixiAceitarConvite({
    super.key,
    required this.produto,
    required this.abrir,
    required this.aceitar,
    required this.textoErro,
    required this.aoConcluir,
    this.palavraPasseMinima = 12,
  });

  /// "Portal do Banco", "Backoffice".
  final String produto;
  final Future<KixiConviteVisto> Function() abrir;
  final Future<void> Function(String palavraPasse, String codigo) aceitar;
  final String Function(Object erro) textoErro;
  final VoidCallback aoConcluir;
  final int palavraPasseMinima;

  @override
  State<KixiAceitarConvite> createState() => _KixiAceitarConviteState();
}

class _KixiAceitarConviteState extends State<KixiAceitarConvite> {
  late final Future<KixiConviteVisto> _convite = widget.abrir();
  final _palavraPasse = TextEditingController();
  final _confirmacao = TextEditingController();
  final _codigo = TextEditingController();
  bool _aEnviar = false;
  bool _concluido = false;
  String? _erro;

  @override
  void dispose() {
    _palavraPasse.dispose();
    _confirmacao.dispose();
    _codigo.dispose();
    super.dispose();
  }

  String? get _problema {
    if (_palavraPasse.text.length < widget.palavraPasseMinima) {
      return 'Mínimo de ${widget.palavraPasseMinima} caracteres.';
    }
    if (_confirmacao.text != _palavraPasse.text) {
      return 'As palavras-passe não coincidem.';
    }
    return null;
  }

  bool get _pronto => _problema == null && _codigo.text.length == 6;

  Future<void> _aceitar() async {
    setState(() {
      _aEnviar = true;
      _erro = null;
    });
    try {
      await widget.aceitar(_palavraPasse.text, _codigo.text);
      if (mounted) setState(() => _concluido = true);
    } on Object catch (e) {
      if (mounted) {
        setState(() {
          _erro = widget.textoErro(e);
          _codigo.clear();
        });
      }
    } finally {
      if (mounted) setState(() => _aEnviar = false);
    }
  }

  /// "ABCD EFGH IJKL ..." (mais fácil de copiar à mão).
  static String _agrupar(String chave) => [
    for (var i = 0; i < chave.length; i += 4)
      chave.substring(i, (i + 4).clamp(0, chave.length)),
  ].join(' ');

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final suave = TextStyle(color: tema.colorScheme.onSurfaceVariant);
    return Scaffold(
      body: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(32),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 460),
            child: FutureBuilder<KixiConviteVisto>(
              future: _convite,
              builder: (context, estado) {
                final filhos = <Widget>[
                  const Align(
                    alignment: Alignment.centerLeft,
                    child: KixiLogo(altura: 32),
                  ),
                  const SizedBox(height: 32),
                ];
                if (estado.connectionState != ConnectionState.done) {
                  filhos.add(const Center(child: CircularProgressIndicator()));
                } else if (estado.hasError) {
                  filhos.addAll([
                    Semantics(
                      header: true,
                      child: Text(
                        'Convite inválido',
                        style: tema.textTheme.headlineSmall,
                      ),
                    ),
                    const SizedBox(height: 16),
                    KixiCaixa(
                      texto: widget.textoErro(estado.error!),
                      tipo: KixiCaixaTipo.erro,
                    ),
                    const SizedBox(height: 16),
                    Text('Peça um convite novo à Kixi Capital.', style: suave),
                  ]);
                } else if (_concluido) {
                  filhos.addAll([
                    Semantics(
                      header: true,
                      child: Text(
                        'Acesso configurado',
                        style: tema.textTheme.headlineSmall,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      'Já pode entrar no ${widget.produto} com o seu e-mail, a '
                      'palavra-passe e um código da aplicação autenticadora.',
                      style: suave,
                    ),
                    const SizedBox(height: 24),
                    FilledButton(
                      onPressed: widget.aoConcluir,
                      child: const Text('Entrar'),
                    ),
                  ]);
                } else {
                  filhos.addAll(_formulario(context, estado.data!, suave));
                }
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: filhos,
                );
              },
            ),
          ),
        ),
      ),
    );
  }

  List<Widget> _formulario(
    BuildContext context,
    KixiConviteVisto convite,
    TextStyle suave,
  ) {
    final tema = Theme.of(context);
    final problema = _palavraPasse.text.isEmpty ? null : _problema;
    return [
      Semantics(
        header: true,
        child: Text(
          'Olá, ${convite.nome}',
          style: tema.textTheme.headlineSmall,
        ),
      ),
      const SizedBox(height: 8),
      Text(
        'Configure o seu acesso ao ${widget.produto} (${convite.email}).',
        style: suave,
      ),
      const SizedBox(height: 24),
      Text(
        '1. Na aplicação autenticadora, adicione uma conta com esta chave',
        style: tema.textTheme.titleSmall,
      ),
      const SizedBox(height: 8),
      Row(
        children: [
          Expanded(
            child: SelectableText(
              _agrupar(convite.chave),
              style: const TextStyle(
                fontFamily: 'monospace',
                fontSize: 16,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
          IconButton(
            tooltip: 'Copiar a chave',
            icon: const Icon(Icons.copy_outlined),
            onPressed: () =>
                Clipboard.setData(ClipboardData(text: convite.chave)),
          ),
        ],
      ),
      Text(
        'Tipo: baseada no tempo (TOTP), 6 algarismos. Não partilhe esta chave.',
        style: suave,
      ),
      const SizedBox(height: 24),
      Text('2. Escolha a palavra-passe', style: tema.textTheme.titleSmall),
      const SizedBox(height: 8),
      TextField(
        controller: _palavraPasse,
        obscureText: true,
        autofillHints: const [AutofillHints.newPassword],
        onChanged: (_) => setState(() {}),
        decoration: const InputDecoration(
          labelText: 'Palavra-passe',
          prefixIcon: Icon(Icons.lock_outline),
        ),
      ),
      const SizedBox(height: 16),
      TextField(
        controller: _confirmacao,
        obscureText: true,
        autofillHints: const [AutofillHints.newPassword],
        onChanged: (_) => setState(() {}),
        decoration: InputDecoration(
          labelText: 'Repetir a palavra-passe',
          prefixIcon: const Icon(Icons.lock_outline),
          errorText: problema,
        ),
      ),
      const SizedBox(height: 24),
      Text(
        '3. Escreva o código que a aplicação mostra',
        style: tema.textTheme.titleSmall,
      ),
      const SizedBox(height: 8),
      TextField(
        controller: _codigo,
        keyboardType: TextInputType.number,
        autofillHints: const [AutofillHints.oneTimeCode],
        inputFormatters: [FilteringTextInputFormatter.digitsOnly],
        maxLength: 6,
        style: const TextStyle(fontSize: 16, letterSpacing: 4.8),
        onChanged: (_) => setState(() {}),
        decoration: const InputDecoration(
          labelText: 'Código da aplicação autenticadora',
          counterText: '',
          prefixIcon: Icon(Icons.key_outlined),
        ),
      ),
      if (_erro != null) ...[
        const SizedBox(height: 16),
        KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
      ],
      const SizedBox(height: 20),
      FilledButton(
        onPressed: _pronto && !_aEnviar ? _aceitar : null,
        child: _aEnviar
            ? const SizedBox.square(
                dimension: 22,
                child: CircularProgressIndicator(strokeWidth: 2.5),
              )
            : const Text('Configurar acesso'),
      ),
    ];
  }
}
