/// Formatos pt-AO (RNF-17). Valores monetários chegam da API em cêntimos (inteiros).
library;

/// 150000000 -> "1.500.000,00 Kz"
String formatarKz(int centimos) {
  final sinal = centimos < 0 ? '-' : '';
  final absoluto = centimos.abs();
  final inteiro = absoluto ~/ 100;
  final decimais = (absoluto % 100).toString().padLeft(2, '0');
  final digitos = inteiro.toString();
  final grupos = StringBuffer();
  for (var i = 0; i < digitos.length; i++) {
    if (i > 0 && (digitos.length - i) % 3 == 0) grupos.write('.');
    grupos.write(digitos[i]);
  }
  return '$sinal$grupos,$decimais Kz';
}

/// 2026-11-20 -> "20/11/2026"
String formatarData(DateTime data) =>
    '${data.day.toString().padLeft(2, '0')}/${data.month.toString().padLeft(2, '0')}/${data.year}';

/// "850.000,00" ou "850000" -> 85000000 cêntimos; null se não for um valor válido.
/// Sem `double` (regra 1): o texto é lido como inteiro e cêntimos.
int? lerKz(String texto) {
  final limpo = texto.replaceAll(RegExp(r'[\s.]|Kz', caseSensitive: false), '');
  final partes = RegExp(r'^(\d{1,13})(?:,(\d{1,2}))?$').firstMatch(limpo);
  if (partes == null) return null;
  final inteiro = int.parse(partes[1]!);
  final decimais = int.parse((partes[2] ?? '0').padRight(2, '0'));
  return inteiro * 100 + decimais;
}

/// Percentagem em texto decimal ("0.30") aplicada a cêntimos, arredondada meio para cima
/// ao cêntimo (regra 6.1), sem `double`. Para pré-visualizar a capacidade (B04).
int aplicarPercentagem(int centimos, String taxa) {
  final partes = taxa.split('.');
  final casas = partes.length > 1 ? partes[1].length : 0;
  final numerador = int.parse(partes.join());
  var denominador = 1;
  for (var i = 0; i < casas; i++) {
    denominador *= 10;
  }
  return (centimos * numerador * 2 + denominador) ~/ (denominador * 2);
}

/// 2026-10-27 09:12 -> "27/10 · 09:12" (fila B03)
String formatarDiaHora(DateTime instante) {
  final local = instante.toLocal();
  String dois(int n) => n.toString().padLeft(2, '0');
  return '${dois(local.day)}/${dois(local.month)} · ${dois(local.hour)}:${dois(local.minute)}';
}
