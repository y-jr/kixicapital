import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

const papeisDoBanco = {Papel.bancoAnalista, Papel.bancoSupervisor};

/// Mockup B01 · Entrar (operador do banco). E-mail, palavra-passe e código da app
/// autenticadora no mesmo passo (RF-BKO-07, TC-19).
class EntrarPagina extends ConsumerStatefulWidget {
  const EntrarPagina({super.key});

  @override
  ConsumerState<EntrarPagina> createState() => _EntrarPaginaState();
}

class _EntrarPaginaState extends ConsumerState<EntrarPagina> {
  final _email = TextEditingController();
  final _palavraPasse = TextEditingController();
  final _codigo = TextEditingController();
  bool _aCarregar = false;
  String? _erro;

  @override
  void dispose() {
    _email.dispose();
    _palavraPasse.dispose();
    _codigo.dispose();
    super.dispose();
  }

  bool get _preenchido =>
      _email.text.contains('@') &&
      _palavraPasse.text.isNotEmpty &&
      _codigo.text.length == 6;

  Future<void> _entrar() async {
    setState(() {
      _aCarregar = true;
      _erro = null;
    });
    try {
      final utilizador = await ref
          .read(autenticacaoProvider)
          .entrarOperador(_email.text.trim(), _palavraPasse.text, _codigo.text);
      if (!papeisDoBanco.contains(utilizador.papel)) {
        // Conta da Kixi ou de participante: não entra no Portal do Banco.
        await ref.read(utilizadorAtualProvider.notifier).sair();
        setState(() => _erro = 'Esta conta não tem acesso ao Portal do Banco.');
        return;
      }
      ref.read(utilizadorAtualProvider.notifier).entrou(utilizador);
    } on Object catch (e) {
      _codigo.clear();
      setState(() => _erro = textoErro(e));
    } finally {
      if (mounted) setState(() => _aCarregar = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final largo = MediaQuery.sizeOf(context).width >= 960;
    final formulario = _formulario(context, mostrarLogo: !largo);
    return Scaffold(
      backgroundColor: Theme.of(context).colorScheme.surface,
      body: largo
          ? Row(
              children: [
                const SizedBox(width: 560, child: _PainelMarca()),
                Expanded(child: formulario),
              ],
            )
          : formulario,
    );
  }

  Widget _formulario(BuildContext context, {required bool mostrarLogo}) {
    final tema = Theme.of(context);
    final suave = TextStyle(color: tema.colorScheme.onSurfaceVariant);
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(32),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 400),
          child: AutofillGroup(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (mostrarLogo) ...[
                  const Align(
                    alignment: Alignment.centerLeft,
                    child: KixiLogo(altura: 32),
                  ),
                  const SizedBox(height: 32),
                ],
                Semantics(
                  header: true,
                  child: Text(
                    'Entrar',
                    style: tema.textTheme.headlineSmall?.copyWith(fontSize: 30),
                  ),
                ),
                const SizedBox(height: 8),
                Text('Use as credenciais do seu banco.', style: suave),
                const SizedBox(height: 24),
                TextField(
                  controller: _email,
                  keyboardType: TextInputType.emailAddress,
                  autofillHints: const [AutofillHints.username],
                  onChanged: (_) => setState(() {}),
                  decoration: const InputDecoration(
                    labelText: 'E-mail institucional',
                    prefixIcon: Icon(Icons.mail_outline),
                  ),
                ),
                const SizedBox(height: 16),
                TextField(
                  controller: _palavraPasse,
                  obscureText: true,
                  autofillHints: const [AutofillHints.password],
                  onChanged: (_) => setState(() {}),
                  decoration: const InputDecoration(
                    labelText: 'Palavra-passe',
                    prefixIcon: Icon(Icons.lock_outline),
                  ),
                ),
                const SizedBox(height: 16),
                TextField(
                  controller: _codigo,
                  keyboardType: TextInputType.number,
                  autofillHints: const [AutofillHints.oneTimeCode],
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  maxLength: 6,
                  style: const TextStyle(fontSize: 16, letterSpacing: 4.8),
                  onChanged: (_) => setState(() {}),
                  onSubmitted: (_) => _preenchido ? _entrar() : null,
                  decoration: const InputDecoration(
                    labelText: 'Código da aplicação autenticadora',
                    helperText:
                        'Dois fatores obrigatórios para todos os operadores.',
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
                  onPressed: _preenchido && !_aCarregar ? _entrar : null,
                  child: _aCarregar
                      ? const SizedBox.square(
                          dimension: 22,
                          child: CircularProgressIndicator(strokeWidth: 2.5),
                        )
                      : const Text('Entrar'),
                ),
                const SizedBox(height: 16),
                Text(
                  'Problemas no acesso? Contacte o supervisor do seu banco.',
                  style: suave,
                  textAlign: TextAlign.center,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _PainelMarca extends StatelessWidget {
  const _PainelMarca();

  @override
  Widget build(BuildContext context) => KixiFundoMarca(
    child: Padding(
      padding: const EdgeInsets.all(56),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const KixiLogo(variante: KixiLogoVariante.negativo, altura: 44),
          const SizedBox(height: 48),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
            decoration: BoxDecoration(
              borderRadius: const BorderRadius.all(Radius.circular(999)),
              border: Border.all(color: KixiCores.menta400),
            ),
            child: const Text(
              'Portal do Banco',
              style: TextStyle(fontWeight: FontWeight.w700),
            ),
          ),
          const SizedBox(height: 26),
          Text.rich(
            const TextSpan(
              text: 'Valide clientes e acompanhe ',
              children: [
                TextSpan(
                  text: 'cada ciclo.',
                  style: TextStyle(color: KixiCores.menta400),
                ),
              ],
            ),
            style: Theme.of(context).textTheme.displaySmall
                ?.copyWith(color: Colors.white, fontSize: 40, height: 1.15),
          ),
          const SizedBox(height: 26),
          for (final (n, texto) in const [
            (1, 'Validar clientes'),
            (2, 'Aprovar candidaturas'),
            (3, 'Acompanhar ciclos'),
          ])
            Padding(
              padding: const EdgeInsets.only(bottom: 14),
              child: Row(
                children: [
                  CircleAvatar(
                    radius: 14,
                    backgroundColor: KixiCores.menta400,
                    child: Text(
                      '$n',
                      style: const TextStyle(
                        color: KixiCores.marinho950,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Text(texto, style: const TextStyle(fontSize: 16)),
                ],
              ),
            ),
          const Spacer(),
          const Row(
            children: [
              Icon(Icons.lock_outline, size: 18),
              SizedBox(width: 10),
              Expanded(
                child: Text(
                  'Acesso restrito a colaboradores autorizados. Todas as ações '
                  'ficam registadas.',
                ),
              ),
            ],
          ),
        ],
      ),
    ),
  );
}
