import 'trinco_entre_separadores_outro.dart'
    if (dart.library.js_interop) 'trinco_entre_separadores_web.dart'
    as plataforma;

/// Corre [acao] com um trinco partilhado por todos os separadores da mesma origem (Web
/// Locks API, `navigator.locks`). Serve para a renovação da sessão na web: o refresh está
/// num cookie partilhado pelos separadores e dois `/auth/refresh` em paralelo contam como
/// reutilização, o que termina a sessão. Com o trinco, os separadores renovam um de cada
/// vez, cada um já com o cookie que o anterior rodou.
///
/// Sem Web Locks (Android, iOS, testes, browser sem suporte ou contexto não seguro) corre
/// [acao] logo; dentro do mesmo separador, o `ClienteApi` já só faz uma renovação de cada
/// vez.
Future<T> comTrincoEntreSeparadores<T>(
  String nome,
  Future<T> Function() acao,
) => plataforma.comTrinco(nome, acao);
