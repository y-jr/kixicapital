import 'dart:typed_data';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'guardar_ficheiro_outro.dart'
    if (dart.library.js_interop) 'guardar_ficheiro_web.dart'
    as plataforma;

/// Entrega um ficheiro ao utilizador (na web, o descarregamento do browser).
typedef GuardarFicheiro = Future<void> Function(
  String nome,
  Uint8List bytes, {
  String tipo,
});

/// Substituível nos testes.
final guardarFicheiroProvider = Provider<GuardarFicheiro>(
  (ref) => plataforma.guardarFicheiro,
);
