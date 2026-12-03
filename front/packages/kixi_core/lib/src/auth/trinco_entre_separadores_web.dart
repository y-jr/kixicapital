import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:web/web.dart' as web;

Future<T> comTrinco<T>(String nome, Future<T> Function() acao) async {
  final navegador = web.window.navigator;
  if (!(navegador as JSObject).has('locks')) return acao();
  late T resultado;
  Object? erro;
  StackTrace? pilha;
  // O erro fica do lado do Dart: atravessar a Promise transformá-lo-ia num erro JS e o
  // ClienteApi deixaria de reconhecer o DioException.
  Future<void> dentro() async {
    try {
      resultado = await acao();
    } on Object catch (e, s) {
      erro = e;
      pilha = s;
    }
  }

  await navegador.locks
      .request(nome, ((web.Lock? _) => dentro().toJS).toJS)
      .toDart;
  if (erro case final e?) Error.throwWithStackTrace(e, pilha!);
  return resultado;
}
