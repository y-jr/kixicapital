import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Rácio de contraste WCAG 2.1 entre duas cores opacas.
double contraste(Color a, Color b) {
  final la = a.computeLuminance();
  final lb = b.computeLuminance();
  return (math.max(la, lb) + 0.05) / (math.min(la, lb) + 0.05);
}

void main() {
  for (final (nome, tema) in [
    ('claro', KixiTema.claro()),
    ('escuro', KixiTema.escuro()),
  ]) {
    group('tema $nome cumpre WCAG 2.1 AA (RNF-17)', () {
      final c = tema.colorScheme;
      final rail = tema.navigationRailTheme;
      final texto = {
        'onPrimary/primary': (c.onPrimary, c.primary),
        'onPrimaryContainer/primaryContainer': (
          c.onPrimaryContainer,
          c.primaryContainer,
        ),
        'onSecondaryContainer/secondaryContainer': (
          c.onSecondaryContainer,
          c.secondaryContainer,
        ),
        'onError/error': (c.onError, c.error),
        'onErrorContainer/errorContainer': (
          c.onErrorContainer,
          c.errorContainer,
        ),
        'onSurface/surface': (c.onSurface, c.surface),
        'onSurface/fundo': (c.onSurface, tema.scaffoldBackgroundColor),
        'onSurfaceVariant/surface': (c.onSurfaceVariant, c.surface),
        'onSurfaceVariant/surfaceContainerHighest': (
          c.onSurfaceVariant,
          c.surfaceContainerHighest,
        ),
        'rail: rótulo ativo': (
          rail.selectedLabelTextStyle!.color!,
          rail.backgroundColor!,
        ),
        'rail: rótulo inativo': (
          rail.unselectedLabelTextStyle!.color!,
          rail.backgroundColor!,
        ),
        'rail: ícone ativo': (
          rail.selectedIconTheme!.color!,
          rail.indicatorColor!,
        ),
      };
      for (final MapEntry(key: par, value: (frente, fundo)) in texto.entries) {
        test('texto $par ≥ 4,5:1', () {
          expect(contraste(frente, fundo), greaterThanOrEqualTo(4.5));
        });
      }

      test('contorno dos campos ≥ 3:1', () {
        expect(contraste(c.outline, c.surface), greaterThanOrEqualTo(3));
      });
    });
  }

  test('botão primário usa o verde da identidade', () {
    expect(KixiTema.claro().colorScheme.primary, KixiCores.verde700);
    expect(KixiGradientes.botao.colors.last, KixiCores.verde700);
  });
}
