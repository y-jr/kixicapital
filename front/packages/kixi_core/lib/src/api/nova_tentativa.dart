import 'problema_api.dart';

/// Política de novas tentativas dos providers (`ProviderScope(retry: novaTentativa)`).
///
/// O Riverpod 3 repete por omissão qualquer `Exception` até 10 vezes. Com a API isso
/// gasta dados em rede fraca (RNF-16) e repete pedidos que vão falhar sempre (401, 403,
/// 404, 422). Aqui só se repete o que pode passar sozinho: sem ligação, 502/503/504, duas
/// vezes, com 2 s e 4 s de espera. O resto mostra o erro com "Tentar de novo".
Duration? novaTentativa(int tentativa, Object erro) {
  if (tentativa >= 2 || erro is! ProblemaApi) return null;
  final transitorio =
      erro.status == 0 || const {502, 503, 504}.contains(erro.status);
  return transitorio ? Duration(seconds: 2 << tentativa) : null;
}
