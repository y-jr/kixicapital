import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Mockup 16 · Perfil e segurança, com as preferências de notificação (RF-NOT-03). A
/// biometria (RF-AUT-07, C) e "Alterar palavra-passe" (sem RF) não aparecem.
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
        Text('NOTIFICAÇÕES', style: tema.textTheme.labelSmall),
        const SizedBox(height: 8),
        const PreferenciasNotificacoes(),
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

final preferenciasProvider =
    FutureProvider.autoDispose<PreferenciasNotificacao>((ref) {
      ref.exigirSessao();
      return ref.watch(notificacoesProvider).preferencias();
    });

/// Ecrã 16 · "Notificações" (RF-NOT-03). Só há dois interruptores: o SMS dos débitos e
/// recebimentos (o e-mail e a app continuam) e as novas kixikilas (opt-in). Os avisos
/// obrigatórios não têm interruptor.
class PreferenciasNotificacoes extends ConsumerStatefulWidget {
  const PreferenciasNotificacoes({super.key});

  @override
  ConsumerState<PreferenciasNotificacoes> createState() =>
      _PreferenciasNotificacoesState();
}

class _PreferenciasNotificacoesState
    extends ConsumerState<PreferenciasNotificacoes> {
  /// A escolha enquanto o PUT não volta (para o interruptor não saltar).
  PreferenciasNotificacao? _local;
  bool _aGuardar = false;

  Future<void> _guardar(PreferenciasNotificacao nova) async {
    setState(() {
      _local = nova;
      _aGuardar = true;
    });
    try {
      final guardadas = await ref
          .read(notificacoesProvider)
          .guardarPreferencias(nova);
      if (mounted) setState(() => _local = guardadas);
    } on Object catch (e) {
      if (!mounted) return;
      setState(() => _local = null); // volta ao que está no servidor
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(textoErro(e))));
    } finally {
      if (mounted) setState(() => _aGuardar = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final preferencias = ref.watch(preferenciasProvider);
    return preferencias.when(
      loading: () => const Card(
        child: Padding(
          padding: EdgeInsets.all(16),
          child: LinearProgressIndicator(),
        ),
      ),
      error: (e, _) => KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
      data: (servidor) {
        final p = _local ?? servidor;
        final obrigatorias = p.obrigatorias
            .map(rotuloCategoriaNotificacao)
            .map((r) => r.toLowerCase())
            .join(', ');
        final sms = p.smsDesligavel
            .map(rotuloCategoriaNotificacao)
            .map((r) => r.toLowerCase())
            .join(' e ');
        return Card(
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 6),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                SwitchListTile(
                  title: const Text('SMS de débitos e recebimentos'),
                  subtitle: Text(
                    'Desligar só tira o SMS${sms.isEmpty ? '' : ' ($sms)'}: '
                    'continuas a receber o aviso por e-mail e na app.',
                  ),
                  value: p.smsDebitosRecebimentos,
                  onChanged: _aGuardar
                      ? null
                      : (v) => _guardar(p.copiar(smsDebitosRecebimentos: v)),
                ),
                SwitchListTile(
                  title: const Text('Alertas de novas kixikilas'),
                  subtitle: const Text(
                    'Opcional. Avisamos quando abrir uma kixikila no mercado.',
                  ),
                  value: p.novasKixikilas,
                  onChanged: _aGuardar
                      ? null
                      : (v) => _guardar(p.copiar(novasKixikilas: v)),
                ),
                if (obrigatorias.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 8, 16, 10),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Icon(
                          Icons.lock_outline,
                          size: 18,
                          color: tema.colorScheme.onSurfaceVariant,
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Text(
                            'Os avisos obrigatórios não se desligam: $obrigatorias.',
                            style: TextStyle(
                              fontSize: 12.5,
                              color: tema.colorScheme.onSurfaceVariant,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
        );
      },
    );
  }
}
