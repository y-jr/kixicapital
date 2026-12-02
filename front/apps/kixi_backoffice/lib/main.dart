import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:kixi_core/kixi_core.dart';

import 'app.dart';

void main() {
  runApp(const ProviderScope(retry: novaTentativa, child: KixiBackofficeApp()));
}
