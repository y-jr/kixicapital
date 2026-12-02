import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

final painelProvider = FutureProvider.autoDispose<PainelBanco>((ref) {
  ref.exigirSessao();
  return ref.watch(candidaturasBancoProvider).painel();
});

const _diasDaSemana = [
  'segunda-feira',
  'terça-feira',
  'quarta-feira',
  'quinta-feira',
  'sexta-feira',
  'sábado',
  'domingo',
];

/// Mockup B02 · Painel do banco: filas, prazos, as contribuições do mês e o próximo ciclo
/// (RF-BKO-02), só com os clientes do banco (TC-17).
// TODO(RF-BKO-05): "Exportar relatório" do mockup.
class PainelPagina extends ConsumerWidget {
  const PainelPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final hoje = DateTime.now();
    final painel = ref.watch(painelProvider);
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Semantics(
          header: true,
          child: Text('Painel', style: tema.textTheme.headlineSmall),
        ),
        const SizedBox(height: 4),
        Text(
          '${_diasDaSemana[hoje.weekday - 1]}, ${formatarData(hoje)}',
          style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
        ),
        const SizedBox(height: 20),
        painel.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (p) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Wrap(
                spacing: 16,
                runSpacing: 16,
                children: [
                  _Kpi(
                    icone: Icons.verified_user_outlined,
                    valor: '${p.validacoesPendentes}',
                    rotulo: 'Validações pendentes',
                    aoTocar: () => context.go('/validacoes'),
                  ),
                  _Kpi(
                    icone: Icons.how_to_reg_outlined,
                    valor: '${p.candidaturasPendentes}',
                    rotulo: 'Candidaturas pendentes',
                    aoTocar: () => context.go('/candidaturas'),
                  ),
                  _Kpi(
                    icone: Icons.person_outline,
                    valor: '${p.clientesAtivos}',
                    rotulo: 'Clientes ativos na Kixi',
                  ),
                  _Kpi(
                    icone: Icons.task_alt,
                    valor:
                        '${p.contribuicoesMes.creditadas}/${p.contribuicoesMes.total}',
                    rotulo:
                        'Contribuições de ${formatarMesAno(hoje).split(' ').first.toLowerCase()}',
                    nota: p.contribuicoesMes.emFalta > 0
                        ? '${p.contribuicoesMes.emFalta} em falta'
                        : null,
                    aoTocar: () => context.go('/ciclos'),
                  ),
                ],
              ),
              const SizedBox(height: 20),
              Wrap(
                spacing: 20,
                runSpacing: 20,
                children: [
                  ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 560),
                    child: Card(
                      child: Padding(
                        padding: const EdgeInsets.all(18),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Text(
                              'Prazos a terminar',
                              style: tema.textTheme.titleMedium,
                            ),
                            const SizedBox(height: 8),
                            if (p.prazos.isEmpty)
                              const Padding(
                                padding: EdgeInsets.symmetric(vertical: 12),
                                child: Text('Nada por decidir.'),
                              ),
                            for (final prazo in p.prazos) _Prazo(prazo: prazo),
                          ],
                        ),
                      ),
                    ),
                  ),
                  ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 560),
                    child: _ProximoCiclo(ciclo: p.proximoCiclo),
                  ),
                ],
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class _Kpi extends StatelessWidget {
  const _Kpi({
    required this.icone,
    required this.valor,
    required this.rotulo,
    this.nota,
    this.aoTocar,
  });

  final IconData icone;
  final String valor;
  final String rotulo;

  /// "2 em falta", ao lado do ícone.
  final String? nota;
  final VoidCallback? aoTocar;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    return SizedBox(
      width: 240,
      child: Card(
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: aoTocar,
          child: Padding(
            padding: const EdgeInsets.all(18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(icone, color: tema.colorScheme.primary),
                    const Spacer(),
                    if (nota != null)
                      Text(
                        nota!,
                        style: TextStyle(
                          fontSize: 12.5,
                          fontWeight: FontWeight.w700,
                          color: tema.colorScheme.error,
                        ),
                      ),
                  ],
                ),
                const SizedBox(height: 10),
                Text(
                  valor,
                  style: tema.textTheme.headlineMedium?.copyWith(
                    fontWeight: FontWeight.w800,
                  ),
                ),
                Text(
                  rotulo,
                  style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _Prazo extends StatelessWidget {
  const _Prazo({required this.prazo});

  final PrazoPainel prazo;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final validacao = prazo.tipo == 'validacao';
    final hoje = DateUtils.dateOnly(DateTime.now());
    final dias = DateUtils.dateOnly(prazo.prazo).difference(hoje).inDays;
    final urgente = dias <= 0;
    return ListTile(
      contentPadding: EdgeInsets.zero,
      onTap: () =>
          context.go(validacao ? '/validacoes/${prazo.id}' : '/candidaturas'),
      leading: CircleAvatar(
        backgroundColor: urgente
            ? esquema.errorContainer
            : KixiCores.avisoClaro,
        child: Icon(
          validacao ? Icons.schedule : Icons.groups_outlined,
          size: 18,
          color: urgente ? esquema.onErrorContainer : KixiCores.aviso,
        ),
      ),
      title: Text(
        validacao
            ? 'Validação · ${prazo.cliente}'
            : 'Candidatura · ${prazo.cliente} · ${prazo.referencia}',
        style: const TextStyle(fontWeight: FontWeight.w600),
      ),
      subtitle: Text(
        'Pedido ${formatarData(prazo.pedidoEm.toLocal()).substring(0, 5)} · '
        'termina ${formatarData(prazo.prazo).substring(0, 5)}',
      ),
      trailing: Text(
        urgente ? 'Hoje' : '$dias ${dias == 1 ? 'dia' : 'dias'}',
        style: TextStyle(
          fontWeight: FontWeight.w700,
          color: urgente ? esquema.error : KixiCores.aviso,
        ),
      ),
    );
  }
}

/// "Próximo ciclo · novembro" (B02): D−5, retorno e D0, com as contribuições do banco.
class _ProximoCiclo extends StatelessWidget {
  const _ProximoCiclo({required this.ciclo});

  final ProximoCicloBanco? ciclo;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final c = ciclo;
    final suave = TextStyle(
      fontSize: 12.5,
      color: tema.colorScheme.onSurfaceVariant,
    );
    Widget passo(String titulo, String texto, {bool atual = false}) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Icon(
              atual ? Icons.radio_button_checked : Icons.radio_button_unchecked,
              size: 14,
              color: atual
                  ? tema.colorScheme.primary
                  : tema.colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  titulo,
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
                Text(texto, style: suave),
              ],
            ),
          ),
        ],
      ),
    );
    String dia(DateTime d) => formatarData(d).substring(0, 5);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    c == null
                        ? 'Próximo ciclo'
                        : 'Próximo ciclo · ${formatarMesAno(c.dataLiquidacao).split(' ').first.toLowerCase()}',
                    style: tema.textTheme.titleMedium,
                  ),
                ),
                if (c != null) KixiEstadoChip(c.estado),
              ],
            ),
            const SizedBox(height: 8),
            if (c == null)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 12),
                child: Text('Sem ciclos agendados com clientes do banco.'),
              )
            else ...[
              Text('${c.referencia} · ciclo ${c.numero}', style: suave),
              const SizedBox(height: 6),
              passo(
                '${dia(c.dataInstrucao)} · D−5 · lote de cobrança',
                '${c.contribuicoes} ${c.contribuicoes == 1 ? 'débito' : 'débitos'} · '
                    '${formatarKz(c.valor)} a transferir para o FLG',
                atual: true,
              ),
              passo(
                'Retorno do banco',
                'Ficheiro de retorno por SFTP antes do D0',
              ),
              passo(
                '${dia(c.dataLiquidacao)} · D0 · pagamento das cabeças',
                'Crédito aos beneficiários pelo banco de custódia',
              ),
              const SizedBox(height: 8),
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton(
                  onPressed: () => context.go('/ciclos/${c.cicloId}'),
                  child: const Text('Ver ciclo'),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
