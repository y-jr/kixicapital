import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

/// Código de 6 dígitos em caixas (mockup 03). Por baixo é um único campo de texto real:
/// funciona com o teclado, colar, o preenchimento automático do SMS e leitores de ecrã.
class KixiCampoCodigo extends StatefulWidget {
  const KixiCampoCodigo({
    super.key,
    required this.controlador,
    this.digitos = 6,
    this.aoCompletar,
    this.rotulo = 'Código de confirmação',
    this.autofocus = true,
  });

  final TextEditingController controlador;
  final int digitos;
  final ValueChanged<String>? aoCompletar;
  final String rotulo;
  final bool autofocus;

  @override
  State<KixiCampoCodigo> createState() => _KixiCampoCodigoState();
}

class _KixiCampoCodigoState extends State<KixiCampoCodigo> {
  final _foco = FocusNode();

  @override
  void initState() {
    super.initState();
    widget.controlador.addListener(_mudou);
    _foco.addListener(_mudou);
  }

  @override
  void dispose() {
    widget.controlador.removeListener(_mudou);
    _foco.dispose();
    super.dispose();
  }

  void _mudou() {
    setState(() {});
    final texto = widget.controlador.text;
    if (texto.length == widget.digitos) widget.aoCompletar?.call(texto);
  }

  @override
  Widget build(BuildContext context) {
    final esquema = Theme.of(context).colorScheme;
    final texto = widget.controlador.text;
    return Stack(
      children: [
        ExcludeSemantics(
          child: Row(
            children: [
              for (var i = 0; i < widget.digitos; i++) ...[
                if (i > 0) const SizedBox(width: 8),
                Expanded(
                  child: AspectRatio(
                    aspectRatio: 0.85,
                    child: DecoratedBox(
                      decoration: BoxDecoration(
                        color: esquema.surfaceContainerLowest,
                        borderRadius: const BorderRadius.all(
                          Radius.circular(12),
                        ),
                        border: Border.all(
                          color:
                              _foco.hasFocus &&
                                  i == texto.length.clamp(0, widget.digitos - 1)
                              ? esquema.primary
                              : esquema.outlineVariant,
                          width: 1.5,
                        ),
                      ),
                      child: Center(
                        child: Text(
                          i < texto.length ? texto[i] : '',
                          style: Theme.of(context).textTheme.headlineSmall,
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
        Positioned.fill(
          child: Opacity(
            opacity: 0,
            child: TextField(
              controller: widget.controlador,
              focusNode: _foco,
              autofocus: widget.autofocus,
              keyboardType: TextInputType.number,
              autofillHints: const [AutofillHints.oneTimeCode],
              maxLength: widget.digitos,
              inputFormatters: [FilteringTextInputFormatter.digitsOnly],
              showCursor: false,
              decoration: InputDecoration(
                labelText: widget.rotulo,
                counterText: '',
              ),
            ),
          ),
        ),
      ],
    );
  }
}
