import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

final ordemProvider = FutureProvider.autoDispose.family<OrdemKixikila, String>((
  ref,
  id,
) {
  ref.exigirSessao();
  return ref.watch(mercadoProvider).ordem(id);
});

/// Mockup O04 · Kixikila — ordem sorteada (RF-ORD-01, RF-ORD-02). O sorteio foi feito pelo
/// sistema quando a última vaga foi aprovada; aqui só se consulta e reproduz.
class OrdemPagina extends ConsumerWidget {
  const OrdemPagina({super.key, required this.id});

  final String id;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final ordem = ref.watch(ordemProvider(id));
    return ListView(
      padding: const EdgeInsets.all(28),
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: () => context.go('/kixikilas'),
            icon: const Icon(Icons.arrow_back, size: 16),
            label: Text(
              ordem.hasValue
                  ? 'Kixikilas / ${ordem.value!.kixikila.referencia}'
                  : 'Kixikilas',
            ),
          ),
        ),
        const SizedBox(height: 8),
        ordem.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (e, _) =>
              KixiCaixa(texto: textoErro(e), tipo: KixiCaixaTipo.erro),
          data: (o) => _Conteudo(o: o),
        ),
      ],
    );
  }
}

class _Conteudo extends StatelessWidget {
  const _Conteudo({required this.o});

  final OrdemKixikila o;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final k = o.kixikila;
    final n = o.linhas.length;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: 16,
          runSpacing: 12,
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  header: true,
                  child: Text(
                    '${k.referencia} · ${k.bancoCriador} · ${k.nivel.rotulo}',
                    style: tema.textTheme.headlineSmall,
                  ),
                ),
                Text(
                  '${formatarKz(k.contribuicaoMensal)}/mês · ${k.participantes} '
                  'participantes · início ${formatarData(k.dataInicio)}',
                  style: TextStyle(color: tema.colorScheme.onSurfaceVariant),
                ),
              ],
            ),
            Wrap(
              spacing: 8,
              children: [
                KixiEstadoChip(k.estado),
                Chip(
                  label: Text('${o.mandatosAceites} de $n mandatos aceites'),
                  backgroundColor: o.mandatosAceites == n
                      ? tema.colorScheme.secondaryContainer
                      : KixiCores.avisoClaro,
                  side: BorderSide.none,
                ),
              ],
            ),
          ],
        ),
        const SizedBox(height: 20),
        Wrap(
          spacing: 20,
          runSpacing: 20,
          crossAxisAlignment: WrapCrossAlignment.start,
          children: [
            _Tabela(o: o),
            SizedBox(
              width: 400,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  _Sorteio(o: o),
                  const SizedBox(height: 16),
                  _Bancos(o: o),
                ],
              ),
            ),
          ],
        ),
      ],
    );
  }
}

class _Tabela extends StatelessWidget {
  const _Tabela({required this.o});

  final OrdemKixikila o;

  @override
  Widget build(BuildContext context) {
    final suave = TextStyle(
      fontSize: 12.5,
      color: Theme.of(context).colorScheme.onSurfaceVariant,
    );
    return Card(
      clipBehavior: Clip.antiAlias,
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: DataTable(
          columnSpacing: 24,
          columns: const [
            DataColumn(label: Text('Posição')),
            DataColumn(label: Text('Recebe em')),
            DataColumn(label: Text('Participante')),
            DataColumn(label: Text('Banco')),
            DataColumn(label: Text('Preferências')),
            DataColumn(label: Text('Mandato')),
          ],
          rows: [
            for (final l in o.linhas)
              DataRow(
                cells: [
                  DataCell(
                    CircleAvatar(
                      radius: 14,
                      backgroundColor: KixiCores.gelo,
                      child: Text(
                        '${l.posicao}',
                        style: const TextStyle(
                          fontWeight: FontWeight.w800,
                          color: KixiCores.marinho950,
                        ),
                      ),
                    ),
                  ),
                  DataCell(Text(formatarData(l.recebeEm))),
                  DataCell(
                    Text(
                      l.participante,
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                  DataCell(Text(l.banco)),
                  DataCell(
                    Text.rich(
                      TextSpan(
                        text: l.preferencias.join(', '),
                        children: [
                          if (l.escolha == null)
                            TextSpan(text: ' (fora da lista)', style: suave)
                          else if (l.escolha! > 1)
                            TextSpan(
                              text: ' (${l.escolha}.ª escolha)',
                              style: suave,
                            ),
                        ],
                      ),
                    ),
                  ),
                  DataCell(KixiEstadoChip(l.mandato)),
                ],
              ),
          ],
        ),
      ),
    );
  }
}

class _Sorteio extends ConsumerStatefulWidget {
  const _Sorteio({required this.o});

  final OrdemKixikila o;

  @override
  ConsumerState<_Sorteio> createState() => _SorteioState();
}

class _SorteioState extends ConsumerState<_Sorteio> {
  bool? _coincide;
  bool _aReproduzir = false;

  Future<void> _reproduzir() async {
    setState(() => _aReproduzir = true);
    try {
      final coincide = await ref
          .read(mercadoProvider)
          .reproduzirOrdem(widget.o.kixikila.id);
      if (mounted) setState(() => _coincide = coincide);
    } on Object catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(textoErro(e))));
      }
    } finally {
      if (mounted) setState(() => _aReproduzir = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final o = widget.o;
    final tema = Theme.of(context);
    final semente = _curto(o.semente);
    final nas2 = o.linhas
        .where((l) => l.escolha != null && l.escolha! <= 2)
        .length;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Icon(Icons.casino_outlined, color: tema.colorScheme.primary),
                const SizedBox(width: 8),
                Text('Sorteio auditável', style: tema.textTheme.titleMedium),
              ],
            ),
            const SizedBox(height: 12),
            _Dado('Fecho', formatarData(o.fechadaEm)),
            _Dado(
              'Compromisso',
              _curto(o.compromisso),
              mono: true,
              completo: o.compromisso,
            ),
            _Dado(
              'Segredo',
              _curto(o.segredo),
              mono: true,
              completo: o.segredo,
            ),
            _Dado('Semente', semente, mono: true, completo: o.semente),
            _Dado(
              'Ordem',
              o.ordemSorteio.map((nome) => nome.split(' ').last).join(', '),
            ),
            _Dado(
              'Satisfeitas',
              '$nas2 de ${o.linhas.length} na 1.ª ou 2.ª escolha',
            ),
            const SizedBox(height: 10),
            OutlinedButton.icon(
              onPressed: _aReproduzir ? null : _reproduzir,
              icon: const Icon(Icons.refresh),
              label: const Text('Reproduzir sorteio'),
            ),
            if (_coincide != null) ...[
              const SizedBox(height: 10),
              KixiCaixa(
                tipo: _coincide! ? KixiCaixaTipo.info : KixiCaixaTipo.erro,
                texto: _coincide!
                    ? 'Reproduzido com a mesma semente: o resultado coincide.'
                    : 'O resultado reproduzido não coincide com o gravado. '
                          'Avise a equipa de risco.',
              ),
            ],
          ],
        ),
      ),
    );
  }
}

String _curto(String hex) => hex.length > 16
    ? '${hex.substring(0, 8)}…${hex.substring(hex.length - 8)}'
    : hex;

class _Dado extends StatelessWidget {
  const _Dado(this.rotulo, this.valor, {this.mono = false, this.completo});

  final String rotulo;
  final String valor;
  final bool mono;
  final String? completo;

  @override
  Widget build(BuildContext context) {
    final texto = Text(
      valor,
      style: TextStyle(
        fontWeight: FontWeight.w600,
        fontFeatures: mono ? const [FontFeature.tabularFigures()] : null,
      ),
    );
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 110,
            child: Text(
              rotulo,
              style: TextStyle(
                color: Theme.of(context).colorScheme.onSurfaceVariant,
              ),
            ),
          ),
          Expanded(
            child: completo == null
                ? texto
                : Tooltip(
                    message: completo,
                    child: SelectionArea(child: texto),
                  ),
          ),
        ],
      ),
    );
  }
}

class _Bancos extends StatelessWidget {
  const _Bancos({required this.o});

  final OrdemKixikila o;

  @override
  Widget build(BuildContext context) {
    final tema = Theme.of(context);
    final bancos = o.bancos.length;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('Bancos envolvidos', style: tema.textTheme.titleMedium),
            const SizedBox(height: 8),
            for (final MapEntry(key: banco, value: n) in o.bancos.entries)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 4),
                child: Row(
                  children: [
                    Expanded(
                      child: Text(
                        banco == o.kixikila.bancoCriador
                            ? '$banco (criador)'
                            : banco,
                      ),
                    ),
                    Text(
                      '$n ${n == 1 ? 'participante' : 'participantes'}',
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ],
                ),
              ),
            const SizedBox(height: 10),
            // A repartição entre bancos é calculada na liquidação (regra 6.1, S4);
            // aqui só se mostra a parte total dos bancos por ciclo, vinda da API.
            KixiCaixa(
              texto:
                  'Comissão dos bancos por ciclo: '
                  '${formatarKz(o.comissaoBancosPorCiclo)}'
                  '${bancos > 1 ? ', a repartir por $bancos bancos' : ''}.',
            ),
          ],
        ),
      ),
    );
  }
}
