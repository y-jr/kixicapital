import 'package:flutter/material.dart';

/// Cores da identidade Kixi (protótipo v1.1): azul-marinho e verde.
abstract final class KixiCores {
  static const marinho = Color(0xFF0A1F5C);
  static const verde = Color(0xFF12C48B);
  static const alerta = Color(0xFFD64545);
}

abstract final class KixiTema {
  static ThemeData claro() => _base(Brightness.light);

  static ThemeData escuro() => _base(Brightness.dark);

  static ThemeData _base(Brightness brilho) {
    final esquema = ColorScheme.fromSeed(
      seedColor: KixiCores.marinho,
      primary: brilho == Brightness.light ? KixiCores.marinho : KixiCores.verde,
      secondary: KixiCores.verde,
      error: KixiCores.alerta,
      brightness: brilho,
    );
    return ThemeData(
      colorScheme: esquema,
      useMaterial3: true,
      visualDensity: VisualDensity.standard,
      cardTheme: const CardThemeData(
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.all(Radius.circular(12)),
        ),
      ),
      inputDecorationTheme: const InputDecorationTheme(
        border: OutlineInputBorder(),
      ),
    );
  }
}
