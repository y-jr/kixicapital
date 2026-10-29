import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'router.dart';

class KixiApp extends ConsumerWidget {
  const KixiApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return MaterialApp.router(
      title: 'Kixi Capital',
      debugShowCheckedModeBanner: false,
      theme: KixiTema.claro(),
      darkTheme: KixiTema.escuro(),
      routerConfig: ref.watch(routerProvider),
    );
  }
}
