import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// O número do sino (barra da app).
final naoLidasProvider = FutureProvider.autoDispose<int>((ref) {
  ref.exigirSessao();
  return ref.watch(notificacoesProvider).naoLidas();
});

/// O sino com as não lidas, na barra do `KixiShell`.
class SinoNotificacoes extends ConsumerWidget {
  const SinoNotificacoes({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final n = ref.watch(naoLidasProvider).value ?? 0;
    return IconButton(
      tooltip: n == 0 ? 'Notificações' : 'Notificações, $n por ler',
      onPressed: () => context.push('/notificacoes'),
      icon: Badge(
        isLabelVisible: n > 0,
        label: Text(n > 99 ? '99+' : '$n'),
        child: const Icon(Icons.notifications_outlined),
      ),
    );
  }
}

/// Mockup 15 · Notificações (RF-NOT-01). O título e o detalhe vêm compostos do servidor;
/// a app só escolhe o ícone e agrupa por "Hoje", "Esta semana" e "Anteriores".
class NotificacoesPagina extends ConsumerStatefulWidget {
  const NotificacoesPagina({super.key});

  @override
  ConsumerState<NotificacoesPagina> createState() => _NotificacoesPaginaState();
}

class _NotificacoesPaginaState extends ConsumerState<NotificacoesPagina> {
  final _itens = <Notificacao>[];
  String? _cursor;
  int _naoLidas = 0;
  bool _aCarregar = true;
  Object? _erro;

  @override
  void initState() {
    super.initState();
    _carregar();
  }

  Future<void> _carregar({bool mais = false}) async {
    setState(() {
      _aCarregar = true;
      _erro = null;
    });
    try {
      final c = await ref
          .read(notificacoesProvider)
          .caixa(cursor: mais ? _cursor : null);
      if (!mounted) return;
      setState(() {
        if (!mais) _itens.clear();
        _itens.addAll(c.itens);
        _cursor = c.proximoCursor;
        _naoLidas = c.naoLidas;
      });
    } on Object catch (e) {
      if (mounted) setState(() => _erro = e);
    } finally {
      if (mounted) setState(() => _aCarregar = false);
    }
  }

  Future<void> _abrir(Notificacao n) async {
    if (!n.lida) {
      try {
        await ref.read(notificacoesProvider).marcarLida(n.id);
        if (!mounted) return;
        setState(() {
          final i = _itens.indexWhere((x) => x.id == n.id);
          if (i >= 0) _itens[i] = n.lidaAgora();
          if (_naoLidas > 0) _naoLidas--;
        });
        ref.invalidate(naoLidasProvider);
      } on Object catch (e) {
        _mostrar(textoErro(e));
        return;
      }
    }
    if (!mounted) return;
    if (n.participacaoId != null && n.categoria == 'mandato') {
      await context.push('/participacao/${n.participacaoId}/mandato');
    } else if (n.kixikilaId != null) {
      await context.push('/kixikila/${n.kixikilaId}');
    }
  }

  Future<void> _marcarTodas() async {
    try {
      await ref.read(notificacoesProvider).marcarTodasLidas();
      if (!mounted) return;
      setState(() {
        for (var i = 0; i < _itens.length; i++) {
          _itens[i] = _itens[i].lidaAgora();
        }
        _naoLidas = 0;
      });
      ref.invalidate(naoLidasProvider);
    } on Object catch (e) {
      _mostrar(textoErro(e));
    }
  }

  void _mostrar(String texto) {
    if (mounted) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(texto)));
    }
  }

  /// "Hoje", "Esta semana" ou "Anteriores".
  static String _grupo(DateTime criadoEm, DateTime agora) {
    final dia = DateUtils.dateOnly(criadoEm.toLocal());
    final hoje = DateUtils.dateOnly(agora);
    if (dia == hoje) return 'Hoje';
    if (hoje.difference(dia).inDays < 7) return 'Esta semana';
    return 'Anteriores';
  }

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final agora = DateTime.now();
    final grupos = <String, List<Notificacao>>{};
    for (final n in _itens) {
      grupos.putIfAbsent(_grupo(n.criadoEm, agora), () => []).add(n);
    }
    return Scaffold(
      appBar: AppBar(
        leading: BackButton(
          onPressed: () =>
              context.canPop() ? context.pop() : context.go('/mercado'),
        ),
        title: const Text('Notificações'),
        actions: [
          TextButton(
            onPressed: _naoLidas > 0 ? _marcarTodas : null,
            child: const Text('Marcar lidas'),
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          if (_erro != null)
            KixiCaixa(texto: textoErro(_erro!), tipo: KixiCaixaTipo.erro),
          if (!_aCarregar && _erro == null && _itens.isEmpty)
            const Padding(
              padding: EdgeInsets.all(32),
              child: Center(child: Text('Sem notificações.')),
            ),
          for (final MapEntry(key: grupo, value: lista) in grupos.entries) ...[
            Padding(
              padding: const EdgeInsets.only(top: 8, bottom: 8),
              child: Text(
                grupo.toUpperCase(),
                style: tema.textTheme.labelSmall,
              ),
            ),
            for (final n in lista)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: _Cartao(notificacao: n, aoTocar: () => _abrir(n)),
              ),
          ],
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
    );
  }
}

class _Cartao extends StatelessWidget {
  const _Cartao({required this.notificacao, required this.aoTocar});

  final Notificacao notificacao;
  final VoidCallback aoTocar;

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final n = notificacao;
    final (icone, fundo, frente) = switch (n.categoria) {
      'debito' ||
      'taxa' => (Icons.event_outlined, KixiCores.avisoClaro, KixiCores.aviso),
      'falha' || 'cancelamento' => (
        Icons.error_outline,
        esquema.errorContainer,
        esquema.onErrorContainer,
      ),
      'recebimento' => (
        Icons.south_west,
        esquema.secondaryContainer,
        esquema.onSecondaryContainer,
      ),
      'validacao' || 'seguranca' => (
        Icons.shield_outlined,
        esquema.secondaryContainer,
        esquema.onSecondaryContainer,
      ),
      'candidatura' || 'ativacao' => (
        Icons.check,
        esquema.secondaryContainer,
        esquema.onSecondaryContainer,
      ),
      'mandato' => (
        Icons.casino_outlined,
        esquema.tertiaryContainer,
        esquema.onTertiaryContainer,
      ),
      _ => (
        Icons.notifications_outlined,
        esquema.tertiaryContainer,
        esquema.onTertiaryContainer,
      ),
    };
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: aoTocar,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              CircleAvatar(
                radius: 18,
                backgroundColor: fundo,
                child: Icon(icone, size: 18, color: frente),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      n.titulo,
                      style: TextStyle(
                        fontWeight: n.lida ? FontWeight.w600 : FontWeight.w800,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      n.detalhe,
                      style: TextStyle(
                        fontSize: 12.5,
                        color: esquema.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
              ),
              if (!n.lida)
                Padding(
                  padding: const EdgeInsets.only(left: 8, top: 6),
                  child: Icon(
                    Icons.circle,
                    size: 10,
                    color: esquema.primary,
                    semanticLabel: 'Por ler',
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}
