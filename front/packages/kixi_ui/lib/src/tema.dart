import 'dart:math' as math;

import 'package:flutter/material.dart';

/// Cores da identidade Kixi, extraídas de "KIXI CAPITA 1.1.pdf".
/// São os tokens de docs/mockups/src/kixi.css (ver docs/identidade/README.md).
abstract final class KixiCores {
  static const marinho950 = Color(0xFF051539); // texto e "Kixi" do logótipo
  static const marinho900 = Color(0xFF031448); // navegação lateral
  static const marinho800 = Color(0xFF001F5F); // fundos de marca
  static const marinho700 = Color(0xFF112A62); // item ativo sobre marinho
  static const azul600 = Color(0xFF00386D);
  static const petroleo = Color(0xFF005E77);
  static const teal700 = Color(0xFF0A4F5F);
  static const teal600 = Color(0xFF0D676F);
  static const verde700 = Color(0xFF06736A); // botões e valores positivos
  static const verde650 = Color(0xFF07866B);
  static const verde600 = Color(0xFF09966F);
  static const verde500 = Color(0xFF0AA972); // barras e "Capital" do logótipo
  static const menta400 = Color(0xFF21C492); // destaque sobre fundo escuro
  static const menta300 = Color(0xFF59E0B2);
  static const verde50 = Color(0xFFD6F5E6);
  static const verde25 = Color(0xFFEEFAF4);
  static const gelo = Color(0xFFE7EDFC);
  static const gelo2 = Color(0xFFEAF1F9);
  static const celeste = Color(0xFF3EAFE1);
  static const fundo = Color(0xFFF6FAFD);
  static const linha = Color(0xFFE3E8EF);
  static const linha2 = Color(0xFFEEF2F7);
  static const texto = marinho950;
  static const suave = Color(0xFF5C687A);
  static const suave2 = Color(0xFF8A94A6);
  static const alerta = Color(0xFFD64545);
  static const alertaEscuro = Color(0xFFB42318);
  static const alertaClaro = Color(0xFFFDECEC);
  static const aviso = Color(0xFF8A5A00);
  static const avisoClaro = Color(0xFFFFF4DE);
}

/// Gradientes da identidade, com os ângulos de kixi.css.
abstract final class KixiGradientes {
  /// Etiquetas e pílulas da apresentação (90°).
  static const marca = LinearGradient(
    colors: [Color(0xFF002861), KixiCores.verde600],
  );

  /// Hero e cartões marinho (120°).
  static const hero = LinearGradient(
    colors: [Color(0xFF001C5B), KixiCores.azul600, KixiCores.petroleo],
    stops: [0, 0.58, 1],
    transform: GradientRotation(math.pi / 6),
  );

  /// Botão primário (135°).
  static const botao = LinearGradient(
    colors: [KixiCores.verde650, KixiCores.verde700],
    transform: GradientRotation(math.pi / 4),
  );

  /// Indicadores em destaque (135°).
  static const destaque = LinearGradient(
    colors: [Color(0xFF1DBF8A), KixiCores.verde500, Color(0xFF08916E)],
    stops: [0, 0.55, 1],
    transform: GradientRotation(math.pi / 4),
  );
}

abstract final class KixiTema {
  /// Plus Jakarta Sans, a fonte do protótipo, empacotada em kixi_ui/fonts (400 a 800).
  static const fonte = 'packages/kixi_ui/PlusJakartaSans';

  static ThemeData claro() => _base(_claro);

  static ThemeData escuro() => _base(_escuro);

  // secondaryContainer é o verde claro dos estados selecionados e positivos
  // (indicador da navegação, KixiEstadoChip, KixiCartaoValor em destaque).
  static final _claro = ColorScheme.fromSeed(seedColor: KixiCores.marinho800)
      .copyWith(
        primary: KixiCores.verde700,
        onPrimary: Colors.white,
        primaryContainer: KixiCores.verde50,
        onPrimaryContainer: KixiCores.verde700,
        secondary: KixiCores.marinho900,
        onSecondary: Colors.white,
        secondaryContainer: KixiCores.verde50,
        onSecondaryContainer: KixiCores.verde700,
        tertiary: KixiCores.petroleo,
        onTertiary: Colors.white,
        tertiaryContainer: KixiCores.gelo,
        onTertiaryContainer: KixiCores.marinho950,
        error: KixiCores.alertaEscuro,
        onError: Colors.white,
        errorContainer: KixiCores.alertaClaro,
        onErrorContainer: KixiCores.alertaEscuro,
        surface: Colors.white,
        onSurface: KixiCores.texto,
        onSurfaceVariant: KixiCores.suave,
        surfaceContainerLowest: Colors.white,
        surfaceContainerLow: Colors.white,
        surfaceContainer: KixiCores.fundo,
        surfaceContainerHigh: KixiCores.linha2,
        surfaceContainerHighest: KixiCores.linha,
        outline: KixiCores.suave,
        outlineVariant: KixiCores.linha,
      );

  // Fundos marinho das páginas escuras da apresentação; menta como destaque.
  static final _escuro =
      ColorScheme.fromSeed(
        seedColor: KixiCores.marinho800,
        brightness: Brightness.dark,
      ).copyWith(
        primary: KixiCores.menta400,
        onPrimary: KixiCores.marinho950,
        primaryContainer: KixiCores.verde700,
        onPrimaryContainer: Colors.white,
        secondary: KixiCores.menta300,
        onSecondary: KixiCores.marinho950,
        secondaryContainer: KixiCores.teal700,
        onSecondaryContainer: KixiCores.verde50,
        tertiary: KixiCores.celeste,
        onTertiary: KixiCores.marinho950,
        surface: KixiCores.marinho950,
        onSurface: KixiCores.gelo,
        onSurfaceVariant: _azulSuave,
        surfaceContainerLowest: const Color(0xFF030F2E),
        surfaceContainerLow: KixiCores.marinho900,
        surfaceContainer: KixiCores.marinho800,
        surfaceContainerHigh: KixiCores.marinho700,
        surfaceContainerHighest: const Color(0xFF1A3672),
        outline: const Color(0xFF6B7DA8),
        outlineVariant: const Color(0xFF1F3366),
      );

  /// Texto secundário sobre marinho (subtítulo da barra lateral nos mockups).
  static const _azulSuave = Color(0xFF8FA3D1);

  static const _rotuloBotao = TextStyle(
    fontFamily: fonte,
    fontSize: 16,
    fontWeight: FontWeight.w700,
  );

  static const _formaBotao = RoundedRectangleBorder(
    borderRadius: BorderRadius.all(Radius.circular(14)),
  );

  static ThemeData _base(ColorScheme esquema) {
    final claro = esquema.brightness == Brightness.light;
    return ThemeData(
      colorScheme: esquema,
      useMaterial3: true,
      fontFamily: fonte,
      scaffoldBackgroundColor: claro ? KixiCores.fundo : esquema.surface,
      visualDensity: VisualDensity.standard,
      textTheme: const TextTheme(
        displaySmall: TextStyle(fontSize: 32, fontWeight: FontWeight.w800),
        headlineSmall: TextStyle(fontSize: 24, fontWeight: FontWeight.w800),
        titleLarge: TextStyle(fontWeight: FontWeight.w800),
        titleMedium: TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
        bodyMedium: TextStyle(fontSize: 14),
        // rótulos em maiúsculas: 0,08 em
        labelSmall: TextStyle(
          fontSize: 11.5,
          fontWeight: FontWeight.w600,
          letterSpacing: 0.92,
        ),
      ),
      appBarTheme: AppBarTheme(
        backgroundColor: esquema.surface,
        foregroundColor: esquema.onSurface,
        surfaceTintColor: Colors.transparent,
        scrolledUnderElevation: 0,
        shape: Border(bottom: BorderSide(color: esquema.outlineVariant)),
      ),
      cardTheme: CardThemeData(
        color: esquema.surfaceContainerLow,
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: const BorderRadius.all(Radius.circular(16)),
          side: BorderSide(color: esquema.outlineVariant),
        ),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          minimumSize: const Size(64, 52),
          shape: _formaBotao,
          textStyle: _rotuloBotao,
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: esquema.onSurface,
          minimumSize: const Size(64, 52),
          shape: _formaBotao,
          side: BorderSide(color: esquema.onSurface, width: 1.5),
          textStyle: _rotuloBotao,
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: esquema.surfaceContainerLowest,
        border: const OutlineInputBorder(
          borderRadius: BorderRadius.all(Radius.circular(12)),
        ),
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: esquema.surface,
      ),
      // barra lateral marinho do protótipo, nos dois temas
      navigationRailTheme: const NavigationRailThemeData(
        backgroundColor: KixiCores.marinho900,
        indicatorColor: KixiCores.marinho700,
        selectedIconTheme: IconThemeData(color: KixiCores.menta400),
        unselectedIconTheme: IconThemeData(color: _azulSuave),
        selectedLabelTextStyle: TextStyle(
          fontFamily: fonte,
          fontSize: 12,
          fontWeight: FontWeight.w700,
          color: Colors.white,
        ),
        unselectedLabelTextStyle: TextStyle(
          fontFamily: fonte,
          fontSize: 12,
          color: _azulSuave,
        ),
      ),
    );
  }
}
