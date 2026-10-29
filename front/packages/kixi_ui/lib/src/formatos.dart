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
