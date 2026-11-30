import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Mockup 06 · Validação bancária pendente (RF-ONB-05). Os estados rejeitada e expirada
/// **não têm mockup**: seguem o mesmo esquema, com o motivo e o que fazer a seguir.
class ValidacaoPagina extends ConsumerWidget {
  const ValidacaoPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final perfil = ref.watch(perfilProvider);
    return Scaffold(
      backgroundColor: Theme.of(context).colorScheme.surface,
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 440),
            child: perfil.when(
              loading: () => const Center(child: CircularProgressIndicator()),
              error: (e, _) => Padding(
                padding: const EdgeInsets.all(24),
                child: KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
              ),
              data: (p) => _Conteudo(perfil: p),
            ),
          ),
        ),
      ),
    );
  }
}

class _Conteudo extends ConsumerWidget {
  const _Conteudo({required this.perfil});

  final Perfil perfil;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final v = perfil.validacao;
    final banco = v?.bancoNome ?? 'teu banco';
    final (icone, cor, titulo, texto) = switch (v?.estado) {
      EstadoValidacao.rejeitada => (
        Icons.cancel_outlined,
        tema.colorScheme.error,
        'O $banco não validou a conta',
        'Vê o motivo abaixo. Para esclarecer, contacta o teu banco.',
      ),
      EstadoValidacao.expirada => (
        Icons.event_busy_outlined,
        KixiCores.aviso,
        'A validação expirou',
        'O $banco tem de validar de novo a tua conta e o salário.',
      ),
      _ => (
        Icons.hourglass_top,
        KixiCores.aviso,
        'Estamos à espera do $banco',
        'O teu banco valida a conta e o salário, normalmente em até '
            '2 dias úteis.',
      ),
    };
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Expanded(
          child: ListView(
            padding: const EdgeInsets.fromLTRB(24, 36, 24, 24),
            children: [
              Center(
                child: CircleAvatar(
                  radius: 44,
                  backgroundColor: KixiCores.avisoClaro,
                  child: Icon(icone, size: 40, color: cor),
                ),
              ),
              const SizedBox(height: 22),
              Semantics(
                header: true,
                child: Text(
                  titulo,
                  textAlign: TextAlign.center,
                  style: tema.textTheme.headlineSmall,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                texto,
                textAlign: TextAlign.center,
                style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
              ),
              const SizedBox(height: 22),
              if (v?.estado == EstadoValidacao.rejeitada &&
                  v?.motivo != null) ...[
                KixiCaixa(
                  texto: 'Motivo: ${v!.motivo}',
                  tipo: KixiCaixaTipo.erro,
                ),
                const SizedBox(height: 16),
              ],
              if (v != null) _LinhaTempo(validacao: v),
            ],
          ),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(24, 8, 24, 20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              OutlinedButton(
                onPressed: () => context.go('/mercado'),
                child: const Text('Ver o mercado'),
              ),
              const SizedBox(height: 8),
              Text(
                'Podes ver as kixikilas, mas só te candidatas depois da validação.',
                textAlign: TextAlign.center,
                style: tema.textTheme.bodySmall?.copyWith(
                  color: tema.colorScheme.onSurfaceVariant,
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

/// Linha do tempo do mockup 06.
class _LinhaTempo extends StatelessWidget {
  const _LinhaTempo({required this.validacao});

  final ValidacaoDoPerfil validacao;

  @override
  Widget build(BuildContext context) {
    final decidida = validacao.decididoEm != null;
    final passos = <(String, String, bool, bool)>[
      ('Conta criada', formatarDiaHora(validacao.pedidoEm), true, false),
      (
        'Pedido enviado ao ${validacao.bancoNome}',
        formatarDiaHora(validacao.pedidoEm),
        true,
        false,
      ),
      (
        'Validação de conta e salário',
        decidida
            ? 'Decidida a ${formatarData(validacao.decididoEm!)}'
            : 'Prazo até ${formatarData(validacao.prazoDecisao)}',
        decidida,
        !decidida,
      ),
      ('Acesso ao mercado', 'Avisamos-te por SMS', false, false),
    ];
    return Card(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(18, 18, 18, 4),
        child: Column(
          children: [
            for (final (i, (titulo, sub, feito, atual)) in passos.indexed)
              _Passo(
                titulo: titulo,
                subtitulo: sub,
                feito: feito,
                atual: atual,
                ultimo: i == passos.length - 1,
              ),
          ],
        ),
      ),
    );
  }
}

class _Passo extends StatelessWidget {
  const _Passo({
    required this.titulo,
    required this.subtitulo,
    required this.feito,
    required this.atual,
    required this.ultimo,
  });

  final String titulo;
  final String subtitulo;
  final bool feito;
  final bool atual;
  final bool ultimo;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final apagado = !feito && !atual;
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Column(
            children: [
              Container(
                width: 22,
                height: 22,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: feito ? esquema.primary : esquema.surface,
                  border: Border.all(
                    color: apagado ? esquema.outlineVariant : esquema.primary,
                    width: 2,
                  ),
                ),
                child: feito
                    ? Icon(Icons.check, size: 14, color: esquema.onPrimary)
                    : null,
              ),
              if (!ultimo)
                Expanded(
                  child: Container(width: 2, color: esquema.outlineVariant),
                ),
            ],
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    titulo,
                    style: TextStyle(
                      fontWeight: FontWeight.w700,
                      color: apagado ? esquema.onSurfaceVariant : null,
                    ),
                  ),
                  Text(
                    subtitulo,
                    style: TextStyle(
                      fontSize: 13,
                      color: esquema.onSurfaceVariant,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
