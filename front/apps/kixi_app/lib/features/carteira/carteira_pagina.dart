import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

final resumoCarteiraProvider = FutureProvider.autoDispose<Carteira>((ref) {
  ref.exigirSessao();
  return ref.watch(carteiraProvider).carteira();
});

/// "150.000,00" (sem o "Kz", nas listas dos mockups).
String _kz(int centimos) => formatarKz(centimos).replaceAll(' Kz', '');

/// "−150.000,00 Kz" / "+495.000,00 Kz": o sinal diz se sai ou entra.
String valorComSinal(int centimos, {bool moeda = true}) {
  final texto = moeda ? formatarKz(centimos.abs()) : _kz(centimos.abs());
  return '${centimos < 0 ? '−' : '+'}$texto';
}

String _diaMes(DateTime d) => formatarData(d).substring(0, 5);

/// Mockups 11 e 20 · Carteira (RF-CAR-01, RF-CAR-02, RF-CAR-03). Tudo vem calculado da
/// API: o compromisso mensal, a capacidade disponível (regra 6.3), os totais e os próximos
/// movimentos. O "Extrato PDF" é do RF-CAR-04 (C) e fica de fora.
class CarteiraPagina extends ConsumerWidget {
  const CarteiraPagina({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final carteira = ref.watch(resumoCarteiraProvider);
    return LayoutBuilder(
      builder: (context, limites) {
        final largo = limites.maxWidth >= 900;
        return ListView(
          padding: EdgeInsets.all(largo ? 28 : 20),
          children: [
            Semantics(
              header: true,
              child: Text('Carteira', style: tema.textTheme.headlineSmall),
            ),
            if (largo) ...[
              const SizedBox(height: 4),
              Text(
                'Compromissos, recebimentos e movimentos consolidados.',
                style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
              ),
            ],
            const SizedBox(height: 16),
            carteira.when(
              loading: () => const Padding(
                padding: EdgeInsets.all(32),
                child: Center(child: CircularProgressIndicator()),
              ),
              error: (e, _) =>
                  KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
              data: (c) => largo ? _Larga(carteira: c) : _Estreita(carteira: c),
            ),
          ],
        );
      },
    );
  }
}

/// Mockup 11 (telemóvel).
class _Estreita extends StatelessWidget {
  const _Estreita({required this.carteira});

  final Carteira carteira;

  @override
  Widget build(BuildContext context) {
    final c = carteira;
    final debito = c.proximoDebito;
    final recebimento = c.proximoRecebimento;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _Comprometido(carteira: c),
        const SizedBox(height: 12),
        Row(
          children: [
            Expanded(
              child: _Mini(
                icone: Icons.north_east,
                rotulo: 'Total contribuído',
                valor: _kz(c.totalContribuido),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: _Mini(
                icone: Icons.south_west,
                rotulo: 'Total recebido',
                valor: _kz(c.totalRecebido),
                positivo: true,
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),
        Row(
          children: [
            Expanded(
              child: _Mini(
                icone: Icons.calendar_today_outlined,
                rotulo: debito == null
                    ? 'Próximo débito'
                    : 'Débito · ${_diaMes(debito.data)}',
                valor: debito == null ? '—' : _kz(debito.valor),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: _Mini(
                icone: Icons.star_outline,
                rotulo: recebimento == null
                    ? 'A receber'
                    : 'A receber · ${_diaMes(recebimento.data)}',
                valor: recebimento == null ? '—' : _kz(recebimento.valor),
                positivo: recebimento != null,
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),
        _Capacidade(carteira: c),
        const SizedBox(height: 12),
        const _LigacaoTaxas(),
        const SizedBox(height: 20),
        const Movimentos(),
      ],
    );
  }
}

/// Mockup 20 (web).
class _Larga extends StatelessWidget {
  const _Larga({required this.carteira});

  final Carteira carteira;

  @override
  Widget build(BuildContext context) {
    final c = carteira;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: 16,
          runSpacing: 16,
          children: [
            SizedBox(width: 280, child: _Comprometido(carteira: c)),
            SizedBox(
              width: 220,
              child: _Kpi(
                icone: Icons.schedule,
                valor: formatarKz(c.reservadoEmAnalise),
                rotulo: 'Reservado em análise',
              ),
            ),
            SizedBox(
              width: 220,
              child: _Kpi(
                icone: Icons.north_east,
                valor: formatarKz(c.totalContribuido),
                rotulo: 'Total contribuído',
              ),
            ),
            SizedBox(
              width: 220,
              child: _Kpi(
                icone: Icons.south_west,
                valor: formatarKz(c.totalRecebido),
                rotulo: 'Total recebido',
                positivo: true,
              ),
            ),
          ],
        ),
        const SizedBox(height: 20),
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Expanded(child: Movimentos(comProximos: true)),
            const SizedBox(width: 20),
            SizedBox(
              width: 380,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  _Capacidade(carteira: c),
                  const SizedBox(height: 16),
                  const ProximosMovimentos(),
                  const SizedBox(height: 16),
                  const _LigacaoTaxas(),
                ],
              ),
            ),
          ],
        ),
      ],
    );
  }
}

class _Comprometido extends StatelessWidget {
  const _Comprometido({required this.carteira});

  final Carteira carteira;

  @override
  Widget build(BuildContext context) => ClipRRect(
    borderRadius: const BorderRadius.all(Radius.circular(16)),
    child: KixiFundoMarca(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'COMPROMETIDO POR MÊS',
              style: TextStyle(fontSize: 11.5),
            ),
            const SizedBox(height: 6),
            Text(
              formatarKz(carteira.comprometidoMes),
              style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                const Expanded(child: Text('Reservado em análise')),
                Text(
                  formatarKz(carteira.reservadoEmAnalise),
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
              ],
            ),
          ],
        ),
      ),
    ),
  );
}

class _Mini extends StatelessWidget {
  const _Mini({
    required this.icone,
    required this.rotulo,
    required this.valor,
    this.positivo = false,
  });

  final IconData icone;
  final String rotulo;
  final String valor;
  final bool positivo;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        child: Row(
          children: [
            Icon(icone, size: 18, color: tema.colorScheme.primary),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(rotulo.toUpperCase(), style: tema.textTheme.labelSmall),
                  Text(
                    valor,
                    style: TextStyle(
                      fontWeight: FontWeight.w800,
                      color: positivo ? tema.colorScheme.primary : null,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _Kpi extends StatelessWidget {
  const _Kpi({
    required this.icone,
    required this.valor,
    required this.rotulo,
    this.positivo = false,
  });

  final IconData icone;
  final String valor;
  final String rotulo;
  final bool positivo;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icone, color: tema.colorScheme.primary),
            const SizedBox(height: 10),
            Text(
              valor,
              style: tema.textTheme.titleLarge?.copyWith(
                color: positivo ? tema.colorScheme.primary : null,
              ),
            ),
            Text(rotulo.toUpperCase(), style: tema.textTheme.labelSmall),
          ],
        ),
      ),
    );
  }
}

/// RF-CAR-01: a capacidade disponível (regra 6.3), calculada pela API.
class _Capacidade extends StatelessWidget {
  const _Capacidade({required this.carteira});

  final Carteira carteira;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Row(
          children: [
            Icon(Icons.speed_outlined, color: tema.colorScheme.primary),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'CAPACIDADE DISPONÍVEL POR MÊS',
                    style: tema.textTheme.labelSmall,
                  ),
                  Text(
                    formatarKz(carteira.capacidadeDisponivel),
                    style: tema.textTheme.titleMedium,
                  ),
                  if (carteira.salarioValidado > 0)
                    Text(
                      'Com o salário validado de '
                      '${formatarKz(carteira.salarioValidado)}',
                      style: TextStyle(
                        fontSize: 12.5,
                        color: tema.colorScheme.onSurfaceVariant,
                      ),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _LigacaoTaxas extends StatelessWidget {
  const _LigacaoTaxas();

  @override
  Widget build(BuildContext context) => Card(
    child: ListTile(
      leading: const Icon(Icons.receipt_long_outlined),
      title: const Text('Taxa anual'),
      subtitle: const Text('Comprovativos dos débitos'),
      trailing: const Icon(Icons.chevron_right),
      onTap: () => context.go('/carteira/taxas'),
    ),
  );
}

/// "Histórico financeiro" com os filtros (ecrã 20) e "Ver mais" (cursor).
class Movimentos extends ConsumerStatefulWidget {
  const Movimentos({super.key, this.comProximos = false});

  /// Só no layout largo, onde aparece o subtítulo "Últimos movimentos".
  final bool comProximos;

  @override
  ConsumerState<Movimentos> createState() => _MovimentosState();
}

class _MovimentosState extends ConsumerState<Movimentos> {
  TipoMovimento _tipo = TipoMovimento.todos;
  final _itens = <Movimento>[];
  String? _cursor;
  bool _aCarregar = true;
  Object? _erro;

  @override
  void initState() {
    super.initState();
    _carregar();
  }

  Future<void> _carregar({bool mais = false}) async {
    final tipo = _tipo;
    setState(() {
      _aCarregar = true;
      _erro = null;
      if (!mais) {
        _itens.clear();
        _cursor = null;
      }
    });
    try {
      final p = await ref
          .read(carteiraProvider)
          .movimentos(tipo: tipo, cursor: mais ? _cursor : null);
      if (!mounted || tipo != _tipo) return;
      setState(() {
        _itens.addAll(p.itens);
        _cursor = p.proximoCursor;
      });
    } on Object catch (e) {
      if (mounted) setState(() => _erro = e);
    } finally {
      if (mounted) setState(() => _aCarregar = false);
    }
  }

  void _filtrar(TipoMovimento tipo) {
    if (tipo == _tipo) return;
    _tipo = tipo;
    _carregar();
  }

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              widget.comProximos ? 'Histórico financeiro' : 'Movimentos',
              style: tema.textTheme.titleMedium,
            ),
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final t in TipoMovimento.values)
                  ChoiceChip(
                    label: Text(t.rotulo),
                    selected: t == _tipo,
                    onSelected: (_) => _filtrar(t),
                  ),
              ],
            ),
            const SizedBox(height: 8),
            if (_erro != null)
              KixiCaixa(texto: textoErro(_erro!), tipo: KixiCaixaTipo.erro)
            else if (!_aCarregar && _itens.isEmpty)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 20),
                child: Text('Ainda não há movimentos.'),
              ),
            for (final m in _itens) _LinhaMovimento(movimento: m),
            if (_aCarregar)
              const Padding(
                padding: EdgeInsets.all(16),
                child: Center(child: CircularProgressIndicator()),
              )
            else if (_cursor != null)
              TextButton(
                onPressed: () => _carregar(mais: true),
                child: const Text('Ver mais'),
              ),
          ],
        ),
      ),
    );
  }
}

class _LinhaMovimento extends StatelessWidget {
  const _LinhaMovimento({required this.movimento});

  final Movimento movimento;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final m = movimento;
    final entra = m.valor > 0;
    final titulo = m.tipo == 'contribuicao' && m.banco != null
        ? '${m.descricao} (${m.banco})'
        : m.descricao;
    final detalhe = [
      formatarData(m.data),
      if (m.comissao != null) 'comissão ${_kz(m.comissao!)} descontada',
      if (m.comissao == null && m.ciclo != null && m.ciclos != null)
        'ciclo ${m.ciclo} de ${m.ciclos}',
    ].join(' · ');
    return ListTile(
      contentPadding: EdgeInsets.zero,
      leading: CircleAvatar(
        backgroundColor: entra
            ? esquema.secondaryContainer
            : esquema.surfaceContainerHighest,
        child: Icon(
          switch (m.tipo) {
            'recebimento' => Icons.south_west,
            'taxa' => Icons.receipt_long_outlined,
            _ => Icons.north_east,
          },
          size: 18,
          color: entra ? esquema.onSecondaryContainer : esquema.onSurface,
        ),
      ),
      title: Text(titulo, style: const TextStyle(fontWeight: FontWeight.w700)),
      subtitle: Text(detalhe),
      trailing: Text(
        valorComSinal(m.valor),
        style: TextStyle(
          fontWeight: FontWeight.w800,
          color: entra ? esquema.primary : null,
        ),
      ),
    );
  }
}

final _proximosProvider = FutureProvider.autoDispose<List<Proximo>>((
  ref,
) async {
  ref.exigirSessao();
  return (await ref.watch(carteiraProvider).movimentos()).proximos;
});

/// "Próximos movimentos" (ecrã 20): o débito no D−5 e o recebimento no D0.
class ProximosMovimentos extends ConsumerWidget {
  const ProximosMovimentos({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tema = Theme.of(context);
    final proximos = ref.watch(_proximosProvider);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('Próximos movimentos', style: tema.textTheme.titleMedium),
            const SizedBox(height: 8),
            proximos.when(
              loading: () => const LinearProgressIndicator(),
              error: (e, _) =>
                  KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
              data: (lista) => Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (lista.isEmpty)
                    const Padding(
                      padding: EdgeInsets.symmetric(vertical: 8),
                      child: Text('Nada agendado.'),
                    ),
                  for (final p in lista) _LinhaProximo(proximo: p),
                ],
              ),
            ),
            const SizedBox(height: 8),
            const KixiCaixa(
              texto:
                  'Datas em fins de semana ou feriados passam para o dia útil '
                  'seguinte.',
            ),
          ],
        ),
      ),
    );
  }
}

class _LinhaProximo extends StatelessWidget {
  const _LinhaProximo({required this.proximo});

  final Proximo proximo;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final p = proximo;
    final recebe = p.tipo == 'recebimento';
    final titulo = switch (p.tipo) {
      'recebimento' => 'recebes ${formatarKz(p.valor)}',
      'taxa' => 'taxa anual ${formatarKz(p.valor)}',
      _ => 'débito ${formatarKz(p.valor)}',
    };
    final detalhe = [
      ?p.referencia,
      if (p.condicional)
        'se o mandato for assinado'
      else if (recebe && p.posicao != null && p.ciclos != null)
        'posição ${p.posicao} de ${p.ciclos}'
      else if (p.ciclo != null && p.ciclos != null)
        'ciclo ${p.ciclo} de ${p.ciclos}',
    ].join(' · ');
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(
            recebe ? Icons.star : Icons.circle_outlined,
            size: 16,
            color: recebe ? esquema.primary : esquema.onSurfaceVariant,
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '${_diaMes(p.data)} · $titulo',
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
                if (detalhe.isNotEmpty)
                  Text(
                    detalhe,
                    style: TextStyle(
                      fontSize: 12.5,
                      color: esquema.onSurfaceVariant,
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
