import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/problema_api.dart';
import '../providers.dart';

/// O id de quem tem a sessão aberta (null = ninguém). Muda ao entrar, ao sair, quando a
/// sessão expira e ao trocar de utilizador; enquanto o [utilizadorAtualProvider] recarrega,
/// mantém o valor anterior.
final idSessaoProvider = Provider<String?>(
  (ref) => ref.watch(utilizadorAtualProvider.select((s) => s.value?.id)),
);

/// Avisa os ecrãs em cache de que a sessão mudou. Fica fora do Riverpod de propósito: no
/// Riverpod 3 um provider sem ouvintes fica em pausa e só reagiria quando voltasse a ser
/// lido, mantendo até lá os dados de quem saiu.
class AvisoDeSessao {
  final _ouvintes = <void Function()>{};

  /// Devolve a função que deixa de ouvir.
  void Function() ouvir(void Function() ouvinte) {
    _ouvintes.add(ouvinte);
    return () => _ouvintes.remove(ouvinte);
  }

  void mudou() {
    for (final ouvinte in [..._ouvintes]) {
      ouvinte();
    }
  }
}

final avisoDeSessaoProvider = Provider<AvisoDeSessao>((ref) => AvisoDeSessao());

/// Sem sessão: o provider falha sem ir à API (o router leva à entrada).
const semSessao = ProblemaApi(
  status: 401,
  codigo: 'sessao_invalida',
  titulo: 'Sem sessão',
);

/// Liga os providers com dados do utilizador à sessão (revisão de segurança do Flutter,
/// S0 passo 4; MASVS-STORAGE). Ao terminar a sessão, os dados saem da memória.
extension DadosDaSessao on Ref {
  /// Para os providers com dados do utilizador (carteira, movimentos, candidaturas,
  /// notificações, filas do banco, lotes...). Recalcula o provider quando a sessão muda, por
  /// isso os dados de quem saiu deixam de estar em memória, mesmo os que estão em cache;
  /// sem sessão, falha com [semSessao] sem fazer o pedido.
  String exigirSessao() {
    final id = watch(idSessaoProvider);
    if (id == null) throw semSessao;
    return id;
  }

  /// Para o estado dos ecrãs (filtros, seleção): volta ao valor inicial quando a sessão
  /// muda, para o próximo utilizador não herdar o que o anterior escolheu.
  void reiniciarComASessao() => watch(idSessaoProvider);

  /// Mantém o resultado de um provider `autoDispose` durante [duracao] depois de o ecrã
  /// sair (ex.: trocar de separador e voltar), para não repetir o pedido (RNF-16). Continua
  /// a recalcular quando as dependências mudam ou com `ref.invalidate`, e sai da memória
  /// logo que a sessão muda.
  void manterEmCache(Duration duracao) {
    final ligacao = keepAlive();
    final temporizador = Timer(duracao, ligacao.close);
    final deixarDeOuvir = read(avisoDeSessaoProvider).ouvir(ligacao.close);
    onDispose(() {
      temporizador.cancel();
      deixarDeOuvir();
    });
  }
}
