import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:kixi_core/kixi_core.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'comum.dart';

enum FinalidadeCodigo {
  /// 2FA do login (RF-AUT-03): devolve a sessão.
  login,

  /// Verificação do telefone a seguir ao registo (RF-AUT-02).
  registo,

  /// Recuperação da palavra-passe (RF-AUT-04): pede também a nova palavra-passe.
  recuperacao,
}

class PedidoCodigo {
  const PedidoCodigo({
    required this.finalidade,
    required this.desafio,
    this.telefone,
  });

  final FinalidadeCodigo finalidade;
  final Desafio desafio;

  /// Só quando a app o conhece (registo, ou login pelo telefone).
  final String? telefone;
}

/// Mockup 03 · Código de confirmação (2FA). A recuperação acrescenta o campo da nova
/// palavra-passe (sem mockup próprio).
class CodigoPagina extends ConsumerStatefulWidget {
  const CodigoPagina({super.key, required this.pedido});

  final PedidoCodigo pedido;

  @override
  ConsumerState<CodigoPagina> createState() => _CodigoPaginaState();
}

class _CodigoPaginaState extends ConsumerState<CodigoPagina> {
  final _codigo = TextEditingController();
  final _novaPalavraPasse = TextEditingController();
  Timer? _relogio;
  late Duration _faltam = widget.pedido.desafio.reenviarEm;
  bool _aCarregar = false;
  String? _erro;
  String? _aviso;

  bool get _recuperacao =>
      widget.pedido.finalidade == FinalidadeCodigo.recuperacao;

  @override
  void initState() {
    super.initState();
    _contar();
  }

  @override
  void dispose() {
    _relogio?.cancel();
    _codigo.dispose();
    _novaPalavraPasse.dispose();
    super.dispose();
  }

  void _contar() {
    _relogio?.cancel();
    _relogio = Timer.periodic(const Duration(seconds: 1), (relogio) {
      if (_faltam <= Duration.zero) {
        relogio.cancel();
        return;
      }
      setState(() => _faltam -= const Duration(seconds: 1));
    });
  }

  bool get _pronto =>
      _codigo.text.length == 6 &&
      (!_recuperacao || _novaPalavraPasse.text.isNotEmpty);

  Future<void> _confirmar() async {
    if (!_pronto || _aCarregar) return;
    setState(() {
      _aCarregar = true;
      _erro = null;
    });
    final auth = ref.read(autenticacaoProvider);
    final desafio = widget.pedido.desafio.id;
    try {
      switch (widget.pedido.finalidade) {
        case FinalidadeCodigo.login:
          final utilizador = await auth.confirmarCodigo(desafio, _codigo.text);
          // A navegação redireciona sozinha para o mercado.
          ref.read(utilizadorAtualProvider.notifier).entrou(utilizador);
        case FinalidadeCodigo.registo:
          await auth.verificarTelefone(desafio, _codigo.text);
          if (mounted) {
            context.go(
              '/entrar',
              extra:
                  'Conta criada e telefone confirmado. Entra para continuar.',
            );
          }
        case FinalidadeCodigo.recuperacao:
          await auth.concluirRecuperacao(
            desafio,
            _codigo.text,
            _novaPalavraPasse.text,
          );
          if (mounted) {
            context.go(
              '/entrar',
              extra: 'Palavra-passe alterada. Entra com a nova palavra-passe.',
            );
          }
      }
    } on Object catch (e) {
      _codigo.clear();
      setState(() => _erro = textoErro(e));
    } finally {
      if (mounted) setState(() => _aCarregar = false);
    }
  }

  Future<void> _reenviar() async {
    setState(() {
      _erro = null;
      _aviso = null;
    });
    try {
      final espera = await ref
          .read(autenticacaoProvider)
          .reenviarCodigo(widget.pedido.desafio.id);
      setState(() {
        _faltam = espera;
        _aviso = 'Enviámos um novo código.';
      });
      _contar();
    } on ProblemaApi catch (e) {
      setState(() {
        _erro = textoErro(e);
        if (e.repetirEm != null && e.codigo == 'reenvio_cedo') {
          _faltam = e.repetirEm!;
          _contar();
        }
      });
    } on Object catch (e) {
      setState(() => _erro = textoErro(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final telefone = widget.pedido.telefone == null
        ? ''
        : telefoneMascarado(widget.pedido.telefone!);
    final minutos = _faltam.inMinutes;
    final segundos = (_faltam.inSeconds % 60).toString().padLeft(2, '0');
    return PaginaAuth(
      filhos: [
        Align(
          alignment: Alignment.centerLeft,
          child: CircleAvatar(
            radius: 32,
            backgroundColor: esquema.primaryContainer,
            child: Icon(Icons.sms_outlined, size: 28, color: esquema.primary),
          ),
        ),
        const SizedBox(height: 24),
        CabecalhoAuth(
          titulo: _recuperacao ? 'Nova palavra-passe' : 'Confirma que és tu',
          texto: telefone.isEmpty
              ? 'Enviámos um código de 6 dígitos para o telefone da tua conta.'
              : 'Enviámos um código de 6 dígitos para $telefone.',
        ),
        const SizedBox(height: 24),
        KixiCampoCodigo(
          controlador: _codigo,
          aoCompletar: (_) {
            setState(() {});
            if (!_recuperacao) _confirmar();
          },
        ),
        const SizedBox(height: 16),
        Center(
          child: _faltam > Duration.zero
              ? Text.rich(
                  TextSpan(
                    text: 'Reenviar código em ',
                    children: [
                      TextSpan(
                        text: '$minutos:$segundos',
                        style: TextStyle(
                          color: esquema.onSurface,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ],
                  ),
                  style: TextStyle(color: esquema.onSurfaceVariant),
                )
              : TextButton(
                  onPressed: _reenviar,
                  child: const Text('Reenviar código'),
                ),
        ),
        if (_recuperacao) ...[
          const SizedBox(height: 16),
          TextField(
            controller: _novaPalavraPasse,
            obscureText: true,
            autofillHints: const [AutofillHints.newPassword],
            onChanged: (_) => setState(() {}),
            decoration: const InputDecoration(
              labelText: 'Nova palavra-passe',
              helperText: 'Usa uma frase longa, com pelo menos 12 caracteres.',
              helperMaxLines: 2,
              prefixIcon: Icon(Icons.lock_outline),
            ),
          ),
        ],
        const SizedBox(height: 16),
        if (_aviso != null) ...[
          KixiCaixa(texto: _aviso!),
          const SizedBox(height: 12),
        ],
        if (_erro != null) ...[
          KixiCaixa(texto: _erro!, tipo: KixiCaixaTipo.erro),
          const SizedBox(height: 12),
        ],
        // Sem números fixos: o limite e a duração do bloqueio são parâmetros por confirmar
        // (regra 8); a API diz quanto falta quando bloqueia.
        const KixiCaixa(
          tipo: KixiCaixaTipo.aviso,
          texto:
              'Depois de várias tentativas erradas, a conta fica bloqueada '
              'durante alguns minutos.',
        ),
      ],
      rodape: [
        BotaoPrincipal(
          rotulo: 'Confirmar',
          aCarregar: _aCarregar,
          aoCarregar: _pronto ? _confirmar : null,
        ),
      ],
    );
  }
}
