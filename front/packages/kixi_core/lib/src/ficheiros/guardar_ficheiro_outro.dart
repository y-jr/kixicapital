import 'dart:typed_data';

/// As apps que descarregam ficheiros (Backoffice) são só web.
Future<void> guardarFicheiro(
  String nome,
  Uint8List bytes, {
  String tipo = 'text/csv;charset=utf-8',
}) async => throw UnsupportedError('Descarregar ficheiros só na web.');
