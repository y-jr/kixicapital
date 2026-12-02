import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Quanto tempo o mercado e a capacidade ficam em memória depois de sair do ecrã
/// (RNF-16, TC-24): trocar de separador e voltar não repete os pedidos. Puxar para
/// atualizar, candidatar-se ou desistir pedem de novo; sair da sessão apaga-os.
const cacheMercado = Duration(minutes: 1);

final capacidadeProvider = FutureProvider.autoDispose<Capacidade>((ref) {
  ref
    ..exigirSessao()
    ..manterEmCache(cacheMercado);
  return ref.watch(mercadoProvider).capacidade();
});

/// Nível escolhido no filtro (null = todos).
final nivelFiltroProvider = NotifierProvider<_Nivel, NivelMercado?>(_Nivel.new);

class _Nivel extends Notifier<NivelMercado?> {
  @override
  NivelMercado? build() {
    ref.reiniciarComASessao();
    return null;
  }

  void escolher(NivelMercado? nivel) => state = nivel;
}

/// Mostrar só as compatíveis (RF-MKT-04)? Por omissão sim, como no mockup 07.
final soCompativeisProvider = NotifierProvider<_Compativeis, bool>(
  _Compativeis.new,
);

class _Compativeis extends Notifier<bool> {
  @override
  bool build() {
    ref.reiniciarComASessao();
    return true;
  }

  void escolher(bool valor) => state = valor;
}

/// Todas as kixikilas do mercado num só pedido; o filtro de nível é aplicado no
/// dispositivo, para mudar de nível não voltar a pedir a lista (RNF-16, TC-24).
final mercadoListaProvider = FutureProvider.autoDispose<List<KixikilaMercado>>((
  ref,
) {
  ref
    ..exigirSessao()
    ..manterEmCache(cacheMercado);
  return ref.watch(mercadoProvider).mercado();
});

/// Mockups 07 (telemóvel) e 19 (web) · Mercado (RF-MKT-03 a 05); 18 sem resultados.
class MercadoPagina extends ConsumerWidget {
  const MercadoPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final nivel = ref.watch(nivelFiltroProvider);
    final lista = ref
        .watch(mercadoListaProvider)
        .whenData(
          (todas) => [
            for (final k in todas)
              if (nivel == null || k.nivel == nivel) k,
          ],
        );
    final soCompativeis = ref.watch(soCompativeisProvider);
    final largo = MediaQuery.sizeOf(context).width >= 900;
    return RefreshIndicator(
      onRefresh: () async {
        ref
          ..invalidate(mercadoListaProvider)
          ..invalidate(capacidadeProvider);
        await ref.read(mercadoListaProvider.future);
      },
      child: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          const _CartaoCapacidade(),
          const SizedBox(height: 16),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              ChoiceChip(
                label: Text(
                  'Compatíveis${_contagem(lista, (k) => k.compativel)}',
                ),
                selected: soCompativeis,
                onSelected: (_) =>
                    ref.read(soCompativeisProvider.notifier).escolher(true),
              ),
              ChoiceChip(
                label: Text('Todas${_contagem(lista, (_) => true)}'),
                selected: !soCompativeis,
                onSelected: (_) =>
                    ref.read(soCompativeisProvider.notifier).escolher(false),
              ),
              PopupMenuButton<NivelMercado?>(
                tooltip: 'Filtrar por nível',
                onSelected: (n) =>
                    ref.read(nivelFiltroProvider.notifier).escolher(n),
                itemBuilder: (_) => [
                  const PopupMenuItem(child: Text('Todos os níveis')),
                  for (final n in NivelMercado.values)
                    PopupMenuItem(value: n, child: Text(n.rotulo)),
                ],
                child: Chip(
                  avatar: const Icon(Icons.filter_list, size: 16),
                  label: Text(nivel?.rotulo ?? 'Nível'),
                ),
              ),
            ],
          ),
          const SizedBox(height: 16),
          lista.when(
            loading: () => const Padding(
              padding: EdgeInsets.all(40),
              child: Center(child: CircularProgressIndicator()),
            ),
            error: (e, _) => _SemLigacao(erro: e),
            data: (todas) {
              final visiveis = [
                for (final k in todas)
                  if (k.compativel || !soCompativeis) k,
              ];
              if (visiveis.isEmpty) return _SemResultados(nivel: nivel);
              final cartoes = [for (final k in visiveis) _CartaoKixikila(k)];
              if (!largo) {
                return Column(
                  children: [
                    for (final c in cartoes)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 12),
                        child: c,
                      ),
                  ],
                );
              }
              return Wrap(
                spacing: 16,
                runSpacing: 16,
                children: [
                  for (final c in cartoes) SizedBox(width: 340, child: c),
                ],
              );
            },
          ),
        ],
      ),
    );
  }

  static String _contagem(
    AsyncValue<List<KixikilaMercado>> lista,
    bool Function(KixikilaMercado) teste,
  ) => lista.hasValue ? ' · ${lista.value!.where(teste).length}' : '';
}

/// Cartão marinho "Capacidade mensal disponível" (07, 19).
class _CartaoCapacidade extends ConsumerWidget {
  const _CartaoCapacidade();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final capacidade = ref.watch(capacidadeProvider);
    return ClipRRect(
      borderRadius: const BorderRadius.all(Radius.circular(16)),
      child: KixiFundoMarca(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(18, 16, 18, 16),
          child: capacidade.when(
            loading: () => const SizedBox(
              height: 60,
              child: Center(child: CircularProgressIndicator()),
            ),
            error: (e, _) => Text(textoErro(e)),
            data: (c) => c.salarioValidado == 0
                ? const Text(
                    'A tua capacidade aparece aqui quando o teu banco validar o '
                    'salário.',
                  )
                : Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Row(
                        children: [
                          const Expanded(
                            child: Text(
                              'CAPACIDADE MENSAL DISPONÍVEL',
                              style: TextStyle(
                                fontSize: 11.5,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
                          Text(
                            'Salário ${formatarKz(c.salarioValidado)}',
                            style: const TextStyle(fontSize: 12),
                          ),
                        ],
                      ),
                      const SizedBox(height: 10),
                      for (final n in const [
                        NivelMercado.terciario,
                        NivelMercado.secundario,
                        NivelMercado.primario,
                      ])
                        if (c.capacidadePorNivel[n] case final total?)
                          _LinhaNivel(
                            nivel: n,
                            disponivel: c.disponivelPorNivel[n] ?? 0,
                            total: total,
                          ),
                    ],
                  ),
          ),
        ),
      ),
    );
  }
}

class _LinhaNivel extends StatelessWidget {
  const _LinhaNivel({
    required this.nivel,
    required this.disponivel,
    required this.total,
  });

  final NivelMercado nivel;
  final int disponivel;
  final int total;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 8),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(child: Text(nivel.rotulo)),
            Text(
              formatarKz(disponivel),
              style: const TextStyle(
                color: KixiCores.menta400,
                fontWeight: FontWeight.w800,
              ),
            ),
          ],
        ),
        const SizedBox(height: 4),
        ClipRRect(
          borderRadius: const BorderRadius.all(Radius.circular(3)),
          child: LinearProgressIndicator(
            value: total == 0 ? 0 : disponivel / total,
            minHeight: 6,
            backgroundColor: Colors.white.withValues(alpha: 0.15),
            color: KixiCores.menta400,
            semanticsLabel:
                'Capacidade disponível no ${nivel.mercado.toLowerCase()}',
          ),
        ),
      ],
    ),
  );
}

/// Motivos de bloqueio (RF-MKT-05) em texto.
String motivoBloqueio(String? motivo) => switch (motivo) {
  'sem_salario_validado' => 'Disponível depois da validação do banco',
  'salario_abaixo_do_minimo' => 'Salário abaixo do mínimo do nível',
  'incumprimento_reportado' => 'Contribuição por regularizar',
  'excede_limite' => 'Fora da capacidade',
  'taxa_anual_em_atraso' => 'Taxa anual por pagar',
  'excecao_aberta' => 'Há uma situação por resolver',
  _ => 'Indisponível',
};

class _CartaoKixikila extends StatelessWidget {
  const _CartaoKixikila(this.k);

  final KixikilaMercado k;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final suave = TextStyle(
      color: tema.colorScheme.onSurfaceVariant,
      fontSize: 12,
    );
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => context.push('/kixikila/${k.id}'),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 14, 16, 14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      k.nivel.mercado,
                      style: TextStyle(
                        color: tema.colorScheme.primary,
                        fontWeight: FontWeight.w700,
                        fontSize: 12,
                      ),
                    ),
                  ),
                  Text('REF. ${k.referencia}', style: suave),
                ],
              ),
              const SizedBox(height: 10),
              Row(
                children: [
                  const Icon(Icons.account_balance_outlined, size: 18),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      k.bancoCriador,
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                  if (k.minhaCandidatura != null)
                    const KixiEstadoChip('em_analise')
                  else
                    Text(
                      k.vagas == 1 ? '1 vaga' : '${k.vagas} vagas',
                      style: TextStyle(
                        color: tema.colorScheme.primary,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                ],
              ),
              const SizedBox(height: 12),
              Row(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'CONTRIBUIÇÃO MENSAL',
                          style: tema.textTheme.labelSmall,
                        ),
                        Text(
                          formatarKz(k.contribuicaoMensal),
                          style: tema.textTheme.titleLarge?.copyWith(
                            fontSize: 22,
                          ),
                        ),
                      ],
                    ),
                  ),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Text('RECEBES', style: tema.textTheme.labelSmall),
                      Text(
                        formatarKz(k.recebes),
                        style: TextStyle(
                          color: tema.colorScheme.primary,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ],
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Wrap(
                spacing: 12,
                children: [
                  Text(
                    '${k.participantes} participantes · ${k.duracaoMeses} meses',
                    style: suave,
                  ),
                  Text('Início ${formatarData(k.dataInicio)}', style: suave),
                ],
              ),
              if (!k.compativel) ...[
                const SizedBox(height: 10),
                Row(
                  children: [
                    Icon(
                      Icons.lock_outline,
                      size: 16,
                      color: tema.colorScheme.error,
                    ),
                    const SizedBox(width: 6),
                    Expanded(
                      child: Text(
                        motivoBloqueio(k.motivoBloqueio),
                        style: TextStyle(
                          color: tema.colorScheme.error,
                          fontWeight: FontWeight.w600,
                          fontSize: 12,
                        ),
                      ),
                    ),
                  ],
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

/// Mockup 18 · sem resultados. "Ativar alertas de mercado" é do RF-NOT (S5).
class _SemResultados extends ConsumerWidget {
  const _SemResultados({required this.nivel});

  final NivelMercado? nivel;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 40, 12, 0),
      child: Column(
        children: [
          CircleAvatar(
            radius: 36,
            backgroundColor: tema.colorScheme.tertiaryContainer,
            child: Icon(
              Icons.search,
              size: 36,
              color: tema.colorScheme.onTertiaryContainer,
            ),
          ),
          const SizedBox(height: 16),
          Text(
            'Ainda não há kixikilas compatíveis',
            textAlign: TextAlign.center,
            style: tema.textTheme.titleLarge?.copyWith(fontSize: 20),
          ),
          const SizedBox(height: 8),
          Text(
            nivel == null
                ? 'Com a tua capacidade atual não há grupos abertos no mercado.'
                : 'Com a tua capacidade atual não há grupos abertos no '
                      '${nivel!.mercado.toLowerCase()}.',
            textAlign: TextAlign.center,
            style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
          ),
          const SizedBox(height: 12),
          TextButton(
            onPressed: () {
              ref.read(nivelFiltroProvider.notifier).escolher(null);
              ref.read(soCompativeisProvider.notifier).escolher(false);
            },
            child: const Text('Ver todos os níveis'),
          ),
        ],
      ),
    );
  }
}

/// Mockup 18 · sem ligação. TODO(RNF-16): mostrar a última lista guardada no dispositivo.
class _SemLigacao extends ConsumerWidget {
  const _SemLigacao({required this.erro});

  final Object erro;

  @override
  Widget build(BuildContext context, WidgetRef ref) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      KixiCaixa(tipo: KixiCaixaTipo.aviso, texto: textoErro(erro)),
      const SizedBox(height: 12),
      OutlinedButton.icon(
        onPressed: () => ref.invalidate(mercadoListaProvider),
        icon: const Icon(Icons.refresh),
        label: const Text('Tentar de novo'),
      ),
    ],
  );
}
