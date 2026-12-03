// Gera os ícones das apps a partir dos SVG oficiais de docs/identidade/logos (regra 11:
// o logótipo nunca se recria; aqui só se rasteriza). Usa o próprio motor do Flutter
// (flutter_svg), sem ferramentas externas, por isso o resultado é reproduzível.
//
// A partir de front/packages/kixi_ui:
//
//     flutter test tool/gerar_icones.dart
//
// Escreve (e substitui):
// - kixi_app/android: mipmaps legados (ic_launcher.png), ícone adaptativo
//   (mipmap-anydpi-v26/ic_launcher.xml: fundo em gradiente com as cores do KixiCores,
//   primeiro plano e camada monocromática com o símbolo) e as cores em values/;
// - kixi_app/ios: o AppIcon inteiro (sem transparência, como a App Store exige);
// - kixi_app, kixi_banco e kixi_backoffice/web: favicon.png e icons/Icon-*.png
//   (normais e "maskable").
//
// Não está em test/, por isso o `melos test` não o corre.
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/painting.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_ui/kixi_ui.dart';

/// Pastas relativas a front/packages/kixi_ui (o diretório onde o `flutter test` corre).
const _logos = '../../../docs/identidade/logos';
const _apps = '../../apps';
const _appsWeb = ['kixi_app', 'kixi_banco', 'kixi_backoffice'];

/// Fundo do ícone (igual ao gradiente `ki-fundo` do SVG oficial), do KixiCores.
const _fundoInicio = KixiCores.marinho800;
const _fundoFim = KixiCores.marinho900;

/// Densidades do Android: fator sobre 1 dp.
const _densidades = {
  'mdpi': 1.0,
  'hdpi': 1.5,
  'xhdpi': 2.0,
  'xxhdpi': 3.0,
  'xxxhdpi': 4.0,
};

void main() {
  testWidgets('gera os ícones das apps', (tester) async {
    await tester.runAsync(() async {
      final icone = File('$_logos/kixi-icone-app.svg').readAsStringSync();
      final simbolo = File('$_logos/kixi-simbolo-negativo.svg')
          .readAsStringSync();
      final simboloBranco = File('$_logos/kixi-simbolo-branco.svg')
          .readAsStringSync();

      final pIcone = await _carregar(icone);
      // Para os ícones que a plataforma recorta (iOS, "maskable"): o mesmo SVG com os
      // cantos retos, para o fundo e os triângulos decorativos chegarem às esquinas. O
      // símbolo não muda.
      final pIconeCheio = await _carregar(_semCantos(icone));
      final pSimbolo = await _carregar(simbolo);
      final pBranco = await _carregar(simboloBranco);

      // Proporção do símbolo no ícone oficial (altura do símbolo / lado do ícone), lida do
      // próprio SVG: `<g transform="translate(x y) scale(s)">` sobre o viewBox do símbolo.
      final escala = double.parse(
        RegExp(r'scale\(([\d.]+)\)').firstMatch(icone)!.group(1)!,
      );
      final proporcao = escala * pSimbolo.size.height / pIcone.size.height;

      // --- Android (só a app dos participantes tem Android) ---
      final res = '$_apps/kixi_app/android/app/src/main/res';
      for (final MapEntry(key: pasta, value: f) in _densidades.entries) {
        // Legado (< Android 8): o ícone oficial, 48 dp.
        await _escrever(
          '$res/mipmap-$pasta/ic_launcher.png',
          await _desenhar(pIcone, (48 * f).round()),
        );
        // Adaptativo: 108 dp, dos quais só os 72 dp do centro ficam visíveis. O símbolo
        // mantém a proporção do ícone oficial dentro da parte visível (e cabe na zona
        // segura de 66 dp).
        final lado = (108 * f).round();
        final altura = lado * 72 / 108 * proporcao;
        await _escrever(
          '$res/mipmap-$pasta/ic_launcher_foreground.png',
          await _desenhar(pSimbolo, lado, alturaSimbolo: altura),
        );
        await _escrever(
          '$res/mipmap-$pasta/ic_launcher_monochrome.png',
          await _desenhar(pBranco, lado, alturaSimbolo: altura),
        );
      }
      _texto('$res/mipmap-anydpi-v26/ic_launcher.xml', '''
<?xml version="1.0" encoding="utf-8"?>
<!-- Gerado por front/packages/kixi_ui/tool/gerar_icones.dart: não editar à mão. -->
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@drawable/ic_launcher_background"/>
    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>
    <monochrome android:drawable="@mipmap/ic_launcher_monochrome"/>
</adaptive-icon>
''');
      _texto('$res/drawable/ic_launcher_background.xml', '''
<?xml version="1.0" encoding="utf-8"?>
<!-- Gerado por front/packages/kixi_ui/tool/gerar_icones.dart: não editar à mão.
     Gradiente do canto superior esquerdo para o inferior direito, como no ícone oficial. -->
<shape xmlns:android="http://schemas.android.com/apk/res/android" android:shape="rectangle">
    <gradient
        android:angle="315"
        android:startColor="@color/kixi_marinho_800"
        android:endColor="@color/kixi_marinho_900"
        android:type="linear"/>
</shape>
''');
      _texto('$res/values/ic_launcher_cores.xml', '''
<?xml version="1.0" encoding="utf-8"?>
<!-- Gerado por front/packages/kixi_ui/tool/gerar_icones.dart a partir de KixiCores. -->
<resources>
    <color name="kixi_marinho_800">${_hex(_fundoInicio)}</color>
    <color name="kixi_marinho_900">${_hex(_fundoFim)}</color>
</resources>
''');

      // --- iOS: sem transparência (a App Store recusa o ícone de 1024 com alfa); o
      // sistema aplica a máscara arredondada. ---
      final appIcon =
          '$_apps/kixi_app/ios/Runner/Assets.xcassets/AppIcon.appiconset';
      final contents = jsonDecode(
        File('$appIcon/Contents.json').readAsStringSync(),
      ) as Map<String, dynamic>;
      for (final img in contents['images'] as List) {
        final m = img as Map<String, dynamic>;
        final ficheiro = m['filename'] as String?;
        if (ficheiro == null) continue;
        final pontos = double.parse((m['size'] as String).split('x').first);
        final fator = double.parse((m['scale'] as String).replaceAll('x', ''));
        await _escrever(
          '$appIcon/$ficheiro',
          await _desenhar(pIconeCheio, (pontos * fator).round(), cheio: true),
        );
      }

      // --- Web (3 apps) ---
      for (final app in _appsWeb) {
        final web = '$_apps/$app/web';
        await _escrever('$web/favicon.png', await _desenhar(pIcone, 32));
        for (final lado in const [192, 512]) {
          await _escrever(
            '$web/icons/Icon-$lado.png',
            await _desenhar(pIcone, lado),
          );
          // "maskable": o fundo ocupa o quadrado todo; o símbolo (54,7 % da altura) fica
          // dentro da zona segura (círculo de 80 %).
          await _escrever(
            '$web/icons/Icon-maskable-$lado.png',
            await _desenhar(pIconeCheio, lado, cheio: true),
          );
        }
      }
    });
  });
}

/// Tira o arredondamento do fundo (`rx`) e os arcos dos cantos dos triângulos
/// decorativos (`M0 rAr r 0 0 1 r 0` passa a `M0 0`). Falha se o SVG oficial mudar.
String _semCantos(String svg) {
  final arco = RegExp(r'M0 \d+A\d+ \d+ 0 0 1 \d+ 0');
  final rx = RegExp(r' rx="\d+"');
  if (rx.allMatches(svg).length != 1 || arco.allMatches(svg).length != 2) {
    throw StateError('kixi-icone-app.svg mudou: rever _semCantos');
  }
  return svg.replaceFirst(rx, '').replaceAll(arco, 'M0 0');
}

Future<PictureInfo> _carregar(String svg) =>
    vg.loadPicture(SvgStringLoader(svg), null);

/// Rasteriza [desenho] num quadrado de [lado] px.
/// - [alturaSimbolo]: desenha centrado com essa altura (camadas do Android adaptativo);
///   sem ela, o desenho ocupa o quadrado todo.
/// - [cheio]: pinta antes o fundo de marca no quadrado inteiro e devolve um PNG sem alfa.
Future<Uint8List> _desenhar(
  PictureInfo desenho,
  int lado, {
  double? alturaSimbolo,
  bool cheio = false,
}) async {
  final gravador = ui.PictureRecorder();
  final tela = Canvas(gravador);
  final quadrado = Rect.fromLTWH(0, 0, lado.toDouble(), lado.toDouble());
  if (cheio) {
    tela.drawRect(
      quadrado,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [_fundoInicio, _fundoFim],
        ).createShader(quadrado),
    );
  }
  final tamanho = desenho.size;
  final escala = alturaSimbolo == null
      ? lado / tamanho.width
      : alturaSimbolo / tamanho.height;
  tela
    ..translate(
      (lado - tamanho.width * escala) / 2,
      (lado - tamanho.height * escala) / 2,
    )
    ..scale(escala)
    ..drawPicture(desenho.picture);
  final imagem = await gravador.endRecording().toImage(lado, lado);
  final bytes = await imagem.toByteData(
    format: ui.ImageByteFormat.rawStraightRgba,
  );
  imagem.dispose();
  return _png(bytes!.buffer.asUint8List(), lado, lado, alfa: !cheio);
}

Future<void> _escrever(String caminho, Uint8List bytes) async {
  File(caminho)
    ..parent.createSync(recursive: true)
    ..writeAsBytesSync(bytes);
  // ignore: avoid_print
  print('  $caminho');
}

void _texto(String caminho, String conteudo) {
  File(caminho)
    ..parent.createSync(recursive: true)
    ..writeAsStringSync(conteudo);
  // ignore: avoid_print
  print('  $caminho');
}

String _hex(Color cor) =>
    '#${(cor.toARGB32() & 0xFFFFFF).toRadixString(16).padLeft(6, '0').toUpperCase()}';

/// PNG de 8 bits por canal: RGBA ou, sem [alfa], RGB (para os ícones opacos do iOS).
Uint8List _png(Uint8List rgba, int largura, int altura, {required bool alfa}) {
  final canais = alfa ? 4 : 3;
  final cru = Uint8List(altura * (1 + largura * canais));
  var o = 0;
  for (var y = 0; y < altura; y++) {
    cru[o++] = 0; // sem filtro
    for (var x = 0; x < largura; x++) {
      final i = (y * largura + x) * 4;
      cru[o++] = rgba[i];
      cru[o++] = rgba[i + 1];
      cru[o++] = rgba[i + 2];
      if (alfa) cru[o++] = rgba[i + 3];
    }
  }
  final saida = BytesBuilder()
    ..add(const [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]);
  void bloco(String tipo, List<int> dados) {
    final corpo = [...ascii.encode(tipo), ...dados];
    saida
      ..add(_u32(dados.length))
      ..add(corpo)
      ..add(_u32(_crc32(corpo)));
  }

  bloco('IHDR', [
    ..._u32(largura),
    ..._u32(altura),
    8, // bits por canal
    alfa ? 6 : 2, // RGBA ou RGB
    0, 0, 0,
  ]);
  bloco('IDAT', ZLibCodec(level: 9).encode(cru));
  bloco('IEND', const []);
  return saida.toBytes();
}

List<int> _u32(int v) => [
  (v >> 24) & 0xFF,
  (v >> 16) & 0xFF,
  (v >> 8) & 0xFF,
  v & 0xFF,
];

final _tabelaCrc = List<int>.generate(256, (n) {
  var c = n;
  for (var k = 0; k < 8; k++) {
    c = (c & 1) != 0 ? 0xEDB88320 ^ (c >> 1) : c >> 1;
  }
  return c;
});

int _crc32(List<int> dados) {
  var c = 0xFFFFFFFF;
  for (final b in dados) {
    c = _tabelaCrc[(c ^ b) & 0xFF] ^ (c >> 8);
  }
  return c ^ 0xFFFFFFFF;
}
