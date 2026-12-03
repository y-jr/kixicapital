import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'sessao.dart';

/// Marca "esta instalação já arrancou". Fica nas preferências da app (UserDefaults no iOS,
/// SharedPreferences no Android), que desaparecem ao desinstalar, ao contrário do Keychain.
abstract interface class MarcaInstalacao {
  Future<bool> existe();
  Future<void> marcar();
}

class MarcaInstalacaoPreferencias implements MarcaInstalacao {
  MarcaInstalacaoPreferencias([SharedPreferencesAsync? preferencias])
    : _preferencias = preferencias ?? SharedPreferencesAsync();

  final SharedPreferencesAsync _preferencias;
  static const _chave = 'kixi.instalacao_iniciada';

  @override
  Future<bool> existe() async => await _preferencias.getBool(_chave) ?? false;

  @override
  Future<void> marcar() => _preferencias.setBool(_chave, true);
}

/// No iOS, o Keychain sobrevive à desinstalação: quem reinstala a app (ou quem recebe o
/// telemóvel em segunda mão) encontraria a sessão do utilizador anterior. No primeiro
/// arranque de cada instalação apagam-se os tokens (revisão de segurança do Flutter, S0
/// passo 4; MASVS-STORAGE-1). Devolve true se apagou.
///
/// A marca só se grava depois de apagar: se apagar falhar, tenta-se no arranque seguinte.
Future<bool> limparSessaoDeOutraInstalacao({
  required MarcaInstalacao marca,
  required ArmazenamentoSessao sessao,
}) async {
  if (await marca.existe()) return false;
  await sessao.terminar();
  await marca.marcar();
  return true;
}

/// Para chamar no `main` antes do `runApp`, só no Android e no iOS (na web o acesso fica
/// em memória e o refresh num cookie HttpOnly). No Android também protege de um restauro de
/// backup, embora a app tenha `allowBackup="false"`.
Future<void> prepararSessaoNoArranque() async {
  if (kIsWeb) return;
  if (defaultTargetPlatform != TargetPlatform.iOS &&
      defaultTargetPlatform != TargetPlatform.android) {
    return;
  }
  await limparSessaoDeOutraInstalacao(
    marca: MarcaInstalacaoPreferencias(),
    sessao: ArmazenamentoSessaoSeguro(),
  );
}
