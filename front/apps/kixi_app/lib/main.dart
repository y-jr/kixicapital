import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_web_plugins/url_strategy.dart';
import 'package:kixi_core/kixi_core.dart';

import 'app.dart';

Future<void> main() async {
  // Na web, caminhos sem "#": a ligação do e-mail (/verificar-email#token=…) usa o
  // fragmento para o token.
  usePathUrlStrategy();
  WidgetsFlutterBinding.ensureInitialized();
  try {
    // Antes de alguém ler a sessão: no iOS o Keychain sobrevive a uma reinstalação.
    await prepararSessaoNoArranque();
  } on Object {
    // Sem as preferências, a app arranca na mesma; tenta-se no próximo arranque.
  }
  runApp(const ProviderScope(retry: novaTentativa, child: KixiApp()));
}
