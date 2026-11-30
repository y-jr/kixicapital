import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_web_plugins/url_strategy.dart';

import 'app.dart';

void main() {
  // Na web, caminhos sem "#": a ligação do e-mail (/verificar-email#token=…) usa o
  // fragmento para o token.
  usePathUrlStrategy();
  runApp(const ProviderScope(child: KixiApp()));
}
