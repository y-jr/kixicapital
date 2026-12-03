import 'dart:async';
import 'dart:js_interop';
import 'dart:typed_data';

import 'package:web/web.dart' as web;

/// Descarrega [bytes] com o nome [nome] (Blob + ligação temporária), sem os mandar a
/// nenhum servidor nem os guardar no browser.
Future<void> guardarFicheiro(
  String nome,
  Uint8List bytes, {
  String tipo = 'text/csv;charset=utf-8',
}) async {
  final blob = web.Blob([bytes.toJS].toJS, web.BlobPropertyBag(type: tipo));
  final url = web.URL.createObjectURL(blob);
  final ligacao = web.HTMLAnchorElement()
    ..href = url
    ..download = nome
    ..style.display = 'none';
  web.document.body!.append(ligacao);
  ligacao.click();
  ligacao.remove();
  // Alguns browsers ainda leem o Blob depois do clique.
  Timer(const Duration(seconds: 30), () => web.URL.revokeObjectURL(url));
}
