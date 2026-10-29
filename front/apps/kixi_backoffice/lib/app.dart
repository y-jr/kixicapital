import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_ui/kixi_ui.dart';

import 'router.dart';

class KixiBackofficeApp extends ConsumerWidget {
  const KixiBackofficeApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return MaterialApp.router(
      title: 'Backoffice Kixi',
      debugShowCheckedModeBanner: false,
      theme: KixiTema.claro(),
      darkTheme: KixiTema.escuro(),
      routerConfig: ref.watch(routerProvider),
    );
  }
}
