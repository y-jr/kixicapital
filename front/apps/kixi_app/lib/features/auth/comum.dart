import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

/// Estrutura comum dos ecrãs de autenticação (mockups 02 a 05): botão de voltar, conteúdo
/// com deslocamento e botões fixos em baixo. Na web, coluna centrada de 440 px.
class PaginaAuth extends StatelessWidget {
  const PaginaAuth({
    super.key,
    required this.filhos,
    this.rodape = const [],
    this.titulo,
    this.aoVoltar,
    this.acaoTopo,
  });

  final List<Widget> filhos;
  final List<Widget> rodape;
  final String? titulo;
  final VoidCallback? aoVoltar;
  final Widget? acaoTopo;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    return Scaffold(
      backgroundColor: esquema.surface,
      appBar: AppBar(
        shape: const Border(),
        title: titulo == null ? null : Text(titulo!),
        leading: IconButton(
          tooltip: 'Voltar',
          icon: const Icon(Icons.arrow_back),
          onPressed:
              aoVoltar ??
              () => context.canPop() ? context.pop() : context.go('/'),
        ),
        actions: [?acaoTopo, const SizedBox(width: 16)],
      ),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 440),
            child: Column(
              children: [
                Expanded(
                  child: ListView(
                    padding: const EdgeInsets.fromLTRB(24, 8, 24, 24),
                    children: filhos,
                  ),
                ),
                if (rodape.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.fromLTRB(24, 8, 24, 20),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: rodape,
                    ),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Título grande + texto de apoio dos mockups ("Entrar na tua conta", "Confirma que és tu").
class CabecalhoAuth extends StatelessWidget {
  const CabecalhoAuth({super.key, required this.titulo, this.texto});

  final String titulo;
  final String? texto;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          header: true,
          child: Text(
            titulo,
            style: tema.textTheme.headlineSmall?.copyWith(fontSize: 28),
          ),
        ),
        if (texto != null) ...[
          const SizedBox(height: 8),
          Text(
            texto!,
            style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
          ),
        ],
      ],
    );
  }
}

/// Botão principal com estado de carregamento (o botão fica inativo enquanto espera).
class BotaoPrincipal extends StatelessWidget {
  const BotaoPrincipal({
    super.key,
    required this.rotulo,
    required this.aoCarregar,
    this.aCarregar = false,
  });

  final String rotulo;
  final VoidCallback? aoCarregar;
  final bool aCarregar;

  @override
  Widget build(BuildContext context) => FilledButton(
    onPressed: aCarregar ? null : aoCarregar,
    child: aCarregar
        ? const SizedBox.square(
            dimension: 22,
            child: CircularProgressIndicator(strokeWidth: 2.5),
          )
        : Text(rotulo),
  );
}

/// "+244 923 ••• 121" (mockup 03). Só para números que a app já conhece.
String telefoneMascarado(String telefone) {
  final digitos = telefone.replaceAll(RegExp(r'\D'), '');
  final nove = digitos.length >= 9 ? digitos.substring(digitos.length - 9) : '';
  if (nove.isEmpty) return '';
  // Espaços inquebráveis: o número nunca se parte entre linhas.
  return '+244 ${nove.substring(0, 3)} ••• ${nove.substring(6)}';
}
