import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_web_plugins/url_strategy.dart';
import 'package:kixi_core/kixi_core.dart';

import 'app.dart';

void main() {
  // Caminhos sem "#" (o Caddy serve o index.html em qualquer caminho): a ligação do convite
  // (/convite#token=…, RF-BKO-07) usa o fragmento só para o token (revisão de segurança M3).
  usePathUrlStrategy();
  runApp(const ProviderScope(retry: novaTentativa, child: KixiBackofficeApp()));
}
