import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api/cliente_api.dart';
import 'auth/sessao.dart';
import 'config.dart';

final configProvider = Provider<KixiConfig>((ref) => KixiConfig.doAmbiente());

final sessaoProvider = Provider<ArmazenamentoSessao>(
  (ref) => ArmazenamentoSessaoSeguro(),
);

final clienteApiProvider = Provider<ClienteApi>(
  (ref) => ClienteApi(
    config: ref.watch(configProvider),
    sessao: ref.watch(sessaoProvider),
  ),
);
