import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Mockup 16 · Perfil e segurança. A biometria (RF-AUT-07), a alteração da palavra-passe
/// e as preferências de notificação (RF-NOT-03) ficam para o S5.
class PerfilPagina extends ConsumerWidget {
  const PerfilPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final perfil = ref.watch(perfilProvider);
    return perfil.when(
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (e, _) => Padding(
        padding: const EdgeInsets.all(24),
        child: KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
      ),
      data: (p) => _Perfil(perfil: p),
    );
  }
}

class _Perfil extends ConsumerWidget {
  const _Perfil({required this.perfil});

  final Perfil perfil;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final v = perfil.validacao;
    final iniciais = perfil.nomeCompleto
        .split(RegExp(r'\s+'))
        .where((p) => p.isNotEmpty)
        .map((p) => p[0])
        .take(2)
        .join()
        .toUpperCase();
    final (estadoTexto, estadoCor) = switch (v?.estado) {
      EstadoValidacao.aprovada => (
        'Validada pelo ${v!.bancoNome}',
        tema.colorScheme.primary,
      ),
      EstadoValidacao.rejeitada => ('Não validada', tema.colorScheme.error),
      EstadoValidacao.expirada => ('Validação expirada', KixiCores.aviso),
      _ => ('Validação pendente', KixiCores.aviso),
    };
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Row(
              children: [
                CircleAvatar(
                  radius: 26,
                  backgroundColor: tema.colorScheme.primaryContainer,
                  child: Text(
                    iniciais,
                    style: TextStyle(
                      color: tema.colorScheme.onPrimaryContainer,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        perfil.nomeCompleto,
                        style: tema.textTheme.titleMedium?.copyWith(
                          fontSize: 17,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Row(
                        children: [
                          Icon(
                            Icons.shield_outlined,
                            size: 14,
                            color: estadoCor,
                          ),
                          const SizedBox(width: 4),
                          Flexible(
                            child: Text(
                              estadoTexto,
                              style: TextStyle(
                                color: estadoCor,
                                fontWeight: FontWeight.w700,
                                fontSize: 13,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
        if (v != null) ...[
          const SizedBox(height: 12),
          Card(
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
              child: Column(
                children: [
                  _Linha(
                    'Salário validado',
                    v.estado == EstadoValidacao.aprovada &&
                            v.salarioValidado != null
                        ? formatarKz(v.salarioValidado!)
                        : '—',
                  ),
                  if (perfil.contaMascarada != null)
                    _Linha('Conta', '${v.bancoNome} ${perfil.contaMascarada}'),
                  if (v.expiraEm != null)
                    _Linha('Revalidação', 'até ${formatarData(v.expiraEm!)}'),
                ],
              ),
            ),
          ),
        ],
        const SizedBox(height: 20),
        Text('SEGURANÇA', style: tema.textTheme.labelSmall),
        const SizedBox(height: 8),
        const Card(
          child: ListTile(
            leading: Icon(Icons.key_outlined),
            title: Text('Dois fatores'),
            trailing: Text('Obrigatório'),
          ),
        ),
        const SizedBox(height: 20),
        OutlinedButton.icon(
          icon: const Icon(Icons.logout),
          label: const Text('Terminar sessão'),
          style: OutlinedButton.styleFrom(
            foregroundColor: tema.colorScheme.error,
            side: BorderSide(color: tema.colorScheme.error, width: 1.5),
          ),
          onPressed: () => ref.read(utilizadorAtualProvider.notifier).sair(),
        ),
      ],
    );
  }
}

class _Linha extends StatelessWidget {
  const _Linha(this.rotulo, this.valor);

  final String rotulo;
  final String valor;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 10),
    child: Row(
      children: [
        Expanded(
          child: Text(
            rotulo,
            style: TextStyle(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
        ),
        Text(valor, style: const TextStyle(fontWeight: FontWeight.w700)),
      ],
    ),
  );
}
