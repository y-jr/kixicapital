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

/// Filtros escolhidos (nível, banco, só compatíveis), aplicados no servidor. Voltam ao
/// valor inicial quando a sessão muda.
final filtroMercadoProvider =
    NotifierProvider<FiltroMercadoAtual, FiltroMercado>(FiltroMercadoAtual.new);

class FiltroMercadoAtual extends Notifier<FiltroMercado> {
  @override
  FiltroMercado build() {
    ref.reiniciarComASessao();
    return const FiltroMercado();
  }

  void nivel(NivelMercado? nivel) => state = state.copiar(nivel: () => nivel);

  void banco(String? bancoId) => state = state.copiar(bancoId: () => bancoId);

  void soCompativeis(bool valor) => state = state.copiar(soCompativeis: valor);

  /// "Ver todos": sem nível, sem banco e também as não compatíveis.
  void limpar() => state = const FiltroMercado(soCompativeis: false);
}

/// O que já se carregou de uma combinação de filtros: as páginas juntas e o cursor da
/// seguinte.
class ListaMercado {
  const ListaMercado({
    required this.itens,
    this.seguinte,
    this.aCarregarMais = false,
    this.erroMais,
  });

  final List<KixikilaMercado> itens;

  /// null = já não há mais páginas.
  final String? seguinte;
  final bool aCarregarMais;

  /// Erro da última página pedida (as anteriores continuam visíveis).
  final Object? erroMais;
}

/// O mercado paginado, uma lista por combinação de filtros (RNF-16, TC-24): cada uma
/// fica [cacheMercado] em memória, por isso voltar a um filtro ou ao separador não repete
/// o pedido. `ref.invalidate(mercadoListaProvider)` recomeça todas do início.
final mercadoListaProvider = AsyncNotifierProvider.autoDispose
    .family<MercadoLista, ListaMercado, FiltroMercado>(MercadoLista.new);

class MercadoLista extends AsyncNotifier<ListaMercado> {
  MercadoLista(this.filtro);

  final FiltroMercado filtro;

  @override
  Future<ListaMercado> build() async {
    ref
      ..exigirSessao()
      ..manterEmCache(cacheMercado);
    final pagina = await ref.watch(mercadoProvider).mercado(filtro: filtro);
    return ListaMercado(itens: pagina.itens, seguinte: pagina.proximoCursor);
  }

  /// A página seguinte (scroll infinito). Não faz nada se já está a pedir ou se não há mais.
  Future<void> carregarMais() async {
    final atual = state.value;
    if (state.isLoading ||
        atual == null ||
        atual.seguinte == null ||
        atual.aCarregarMais) {
      return;
    }
    state = AsyncData(
      ListaMercado(
        itens: atual.itens,
        seguinte: atual.seguinte,
        aCarregarMais: true,
      ),
    );
    ListaMercado seguinte;
    try {
      final pagina = await ref
          .read(mercadoProvider)
          .mercado(filtro: filtro, cursor: atual.seguinte);
      seguinte = ListaMercado(
        itens: [...atual.itens, ...pagina.itens],
        seguinte: pagina.proximoCursor,
      );
    } on Object catch (e) {
      seguinte = ListaMercado(
        itens: atual.itens,
        seguinte: atual.seguinte,
        erroMais: e,
      );
    }
    // Entretanto puxou-se para atualizar (ou mudou a sessão): esta página já não conta.
    if (!ref.mounted || !identical(state.value?.itens, atual.itens)) return;
    state = AsyncData(seguinte);
  }
}

/// Mockups 07 (telemóvel) e 19 (web) · Mercado (RF-MKT-03 a 05); 18 sem resultados.
/// Lista paginada no servidor, com scroll infinito.
class MercadoPagina extends ConsumerWidget {
  const MercadoPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final filtro = ref.watch(filtroMercadoProvider);
    final lista = ref.watch(mercadoListaProvider(filtro));
    final largo = MediaQuery.sizeOf(context).width >= 900;
    return RefreshIndicator(
      onRefresh: () async {
        ref
          ..invalidate(mercadoListaProvider)
          ..invalidate(capacidadeProvider);
        await ref.read(mercadoListaProvider(filtro).future);
      },
      child: ListView(
        // Puxar para atualizar também com poucas kixikilas.
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(20),
        children: [
          const _CartaoCapacidade(),
          const SizedBox(height: 16),
          _Filtros(filtro: filtro, largo: largo),
          const SizedBox(height: 16),
          ...lista.when(
            loading: () => const [
              Padding(
                padding: EdgeInsets.all(40),
                child: Center(child: CircularProgressIndicator()),
              ),
            ],
            error: (e, _) => [_SemLigacao(erro: e)],
            data: (l) => l.itens.isEmpty
                ? [_SemResultados(filtro: filtro)]
                : [
                    if (largo)
                      Wrap(
                        spacing: 16,
                        runSpacing: 16,
                        children: [
                          for (final k in l.itens)
                            SizedBox(width: 340, child: _CartaoKixikila(k)),
                        ],
                      )
                    else
                      for (final k in l.itens)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: _CartaoKixikila(k),
                        ),
                    _FimDaLista(filtro: filtro, lista: l),
                  ],
          ),
        ],
      ),
    );
  }
}

/// Compatíveis/Todas, nível e, na web larga (mockup 19), banco.
class _Filtros extends ConsumerWidget {
  const _Filtros({required this.filtro, required this.largo});

  final FiltroMercado filtro;
  final bool largo;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final escolher = ref.read(filtroMercadoProvider.notifier);
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        ChoiceChip(
          label: const Text('Compatíveis'),
          selected: filtro.soCompativeis,
          onSelected: (_) => escolher.soCompativeis(true),
        ),
        ChoiceChip(
          label: const Text('Todas'),
          selected: !filtro.soCompativeis,
          onSelected: (_) => escolher.soCompativeis(false),
        ),
        if (largo)
          for (final n in const [
            NivelMercado.terciario,
            NivelMercado.secundario,
            NivelMercado.primario,
          ])
            FilterChip(
              label: Text(n.rotulo),
              selected: filtro.nivel == n,
              onSelected: (sim) => escolher.nivel(sim ? n : null),
            )
        else
          // Valores em registo: um item com valor null não chama o onSelected.
          PopupMenuButton<(NivelMercado?,)>(
            tooltip: 'Filtrar por nível',
            onSelected: (v) => escolher.nivel(v.$1),
            itemBuilder: (_) => [
              const PopupMenuItem(
                value: (null,),
                child: Text('Todos os níveis'),
              ),
              for (final n in NivelMercado.values)
                PopupMenuItem(value: (n,), child: Text(n.rotulo)),
            ],
            child: Chip(
              avatar: const Icon(Icons.filter_list, size: 16),
              label: Text(filtro.nivel?.rotulo ?? 'Nível'),
            ),
          ),
        if (largo) _FiltroBanco(bancoId: filtro.bancoId),
      ],
    );
  }
}

/// Mockup 19 · filtro por banco criador (GET /bancos, só na web larga).
class _FiltroBanco extends ConsumerWidget {
  const _FiltroBanco({required this.bancoId});

  final String? bancoId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final bancos = ref.watch(listaBancosProvider).value ?? const <Banco>[];
    String? nome;
    for (final b in bancos) {
      if (b.id == bancoId) nome = b.codigo;
    }
    return PopupMenuButton<(String?,)>(
      tooltip: 'Filtrar por banco',
      enabled: bancos.isNotEmpty,
      onSelected: (v) => ref.read(filtroMercadoProvider.notifier).banco(v.$1),
      itemBuilder: (_) => [
        const PopupMenuItem(value: (null,), child: Text('Todos os bancos')),
        for (final b in bancos)
          PopupMenuItem(value: (b.id,), child: Text(b.nome)),
      ],
      child: Chip(
        avatar: const Icon(Icons.filter_list, size: 16),
        label: Text(nome ?? 'Banco'),
      ),
    );
  }
}

/// Fim da lista: pede a página seguinte quando aparece no ecrã, mostra que está a
/// carregar e, se falhar, o erro com "Tentar de novo".
class _FimDaLista extends ConsumerWidget {
  const _FimDaLista({required this.filtro, required this.lista});

  final FiltroMercado filtro;
  final ListaMercado lista;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final notifier = ref.read(mercadoListaProvider(filtro).notifier);
    if (lista.erroMais case final erro?) {
      return Padding(
        padding: const EdgeInsets.only(top: 4),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            KixiCaixa(tipo: KixiCaixaTipo.aviso, texto: textoErro(erro)),
            const SizedBox(height: 12),
            OutlinedButton.icon(
              onPressed: notifier.carregarMais,
              icon: const Icon(Icons.refresh),
              label: const Text('Tentar de novo'),
            ),
          ],
        ),
      );
    }
    if (lista.seguinte == null) return const SizedBox.shrink();
    // Uma chave por página: cada nova página volta a montar o gatilho. A lista só o
    // constrói quando está perto do ecrã.
    return _Gatilho(
      key: ValueKey(lista.itens.length),
      aoAparecer: notifier.carregarMais,
    );
  }
}

class _Gatilho extends StatefulWidget {
  const _Gatilho({super.key, required this.aoAparecer});

  final VoidCallback aoAparecer;

  @override
  State<_Gatilho> createState() => _GatilhoState();
}

class _GatilhoState extends State<_Gatilho> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) widget.aoAparecer();
    });
  }

  @override
  Widget build(BuildContext context) => const Padding(
    padding: EdgeInsets.all(16),
    child: Center(
      child: CircularProgressIndicator(
        semanticsLabel: 'A carregar mais kixikilas',
      ),
    ),
  );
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
  const _SemResultados({required this.filtro});

  final FiltroMercado filtro;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final nivel = filtro.nivel;
    final comFiltros =
        filtro.soCompativeis || nivel != null || filtro.bancoId != null;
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
            filtro.soCompativeis
                ? 'Ainda não há kixikilas compatíveis'
                : 'Não há kixikilas abertas',
            textAlign: TextAlign.center,
            style: tema.textTheme.titleLarge?.copyWith(fontSize: 20),
          ),
          const SizedBox(height: 8),
          Text(
            !filtro.soCompativeis
                ? 'Não há grupos abertos no mercado com estes filtros.'
                : nivel == null
                ? 'Com a tua capacidade atual não há grupos abertos no mercado.'
                : 'Com a tua capacidade atual não há grupos abertos no '
                      '${nivel.mercado.toLowerCase()}.',
            textAlign: TextAlign.center,
            style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
          ),
          if (comFiltros) ...[
            const SizedBox(height: 12),
            TextButton(
              onPressed: ref.read(filtroMercadoProvider.notifier).limpar,
              child: const Text('Ver todos os níveis'),
            ),
          ],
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
        onPressed: () => ref.invalidate(
          mercadoListaProvider(ref.read(filtroMercadoProvider)),
        ),
        icon: const Icon(Icons.refresh),
        label: const Text('Tentar de novo'),
      ),
    ],
  );
}
