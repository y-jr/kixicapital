/// Formatos pt-AO (RNF-17). Valores monetários chegam da API em cêntimos (inteiros).
library;

import 'package:flutter/services.dart';

/// 150000000 -> "1.500.000,00 Kz"
String formatarKz(int centimos) {
  final sinal = centimos < 0 ? '-' : '';
  final absoluto = centimos.abs();
  final inteiro = absoluto ~/ 100;
  final decimais = (absoluto % 100).toString().padLeft(2, '0');
  return '$sinal${_agrupar(inteiro)},$decimais Kz';
}

/// 1234567 -> "1.234.567" (contagens nas tabelas).
String formatarInteiro(int valor) =>
    '${valor < 0 ? '-' : ''}${_agrupar(valor.abs())}';

String _agrupar(int absoluto) {
  final digitos = absoluto.toString();
  final grupos = StringBuffer();
  for (var i = 0; i < digitos.length; i++) {
    if (i > 0 && (digitos.length - i) % 3 == 0) grupos.write('.');
    grupos.write(digitos[i]);
  }
  return grupos.toString();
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

const _meses = [
  'Janeiro',
  'Fevereiro',
  'Março',
  'Abril',
  'Maio',
  'Junho',
  'Julho',
  'Agosto',
  'Setembro',
  'Outubro',
  'Novembro',
  'Dezembro',
];

/// 2026-12 -> "Dezembro 2026"; curto: "Dez 2026" (ecrãs 09 e 10).
String formatarMesAno(DateTime data, {bool curto = false}) {
  final nome = _meses[data.month - 1];
  return '${curto ? nome.substring(0, 3) : nome} ${data.year}';
}

/// O mês da posição `posicao` (1 = primeiro mês) de uma kixikila que começa em `inicio`.
DateTime mesDaPosicao(DateTime inicio, int posicao) =>
    DateTime(inicio.year, inicio.month + posicao - 1);

/// "14/03/1991" -> DateTime, ou null se não for uma data válida.
DateTime? lerData(String texto) {
  final partes = RegExp(r'^(\d{2})/(\d{2})/(\d{4})$').firstMatch(texto.trim());
  if (partes == null) return null;
  final dia = int.parse(partes[1]!);
  final mes = int.parse(partes[2]!);
  final ano = int.parse(partes[3]!);
  final data = DateTime(ano, mes, dia);
  return data.day == dia && data.month == mes ? data : null;
}

/// Insere as barras da data enquanto se escreve: 14031991 -> 14/03/1991.
class FormatoDataDigitada extends TextInputFormatter {
  @override
  TextEditingValue formatEditUpdate(
    TextEditingValue antes,
    TextEditingValue depois,
  ) {
    final digitos = depois.text.replaceAll(RegExp(r'\D'), '');
    final buffer = StringBuffer();
    for (var i = 0; i < digitos.length && i < 8; i++) {
      if (i == 2 || i == 4) buffer.write('/');
      buffer.write(digitos[i]);
    }
    final texto = buffer.toString();
    return TextEditingValue(
      text: texto,
      selection: TextSelection.collapsed(offset: texto.length),
    );
  }
}

/// Fração decimal em texto ("0.012") -> "1,2%". Sem `double`: só se desloca a vírgula.
String formatarPercentagem(String fracao) {
  final negativo = fracao.startsWith('-');
  final limpo = negativo ? fracao.substring(1) : fracao;
  final partes = limpo.split('.');
  final inteiro = partes[0];
  final decimais = (partes.length > 1 ? partes[1] : '').padRight(2, '0');
  var parteInteira = (inteiro + decimais.substring(0, 2)).replaceFirst(
    RegExp(r'^0+(?=\d)'),
    '',
  );
  if (parteInteira.isEmpty) parteInteira = '0';
  final resto = decimais.substring(2).replaceFirst(RegExp(r'0+$'), '');
  return '${negativo ? '-' : ''}$parteInteira${resto.isEmpty ? '' : ',$resto'}%';
}

/// "1,2" ou "1,2%" -> "0.012" (fração em texto, para a API); null se não for válida. Sem
/// `double`.
String? lerPercentagem(String texto) {
  final limpo = texto.replaceAll(RegExp(r'[\s%]'), '').replaceAll('.', ',');
  final partes = RegExp(r'^(\d{1,3})(?:,(\d{1,6}))?$').firstMatch(limpo);
  if (partes == null) return null;
  final digitos = '${partes[1]!.padLeft(3, '0')}${partes[2] ?? ''}';
  // Duas casas para a esquerda: 001,2 -> 0.012
  final inteiro = digitos.substring(
    0,
    digitos.length - (partes[2]?.length ?? 0) - 2,
  );
  final fracao = digitos.substring(
    digitos.length - (partes[2]?.length ?? 0) - 2,
  );
  final i = inteiro.replaceFirst(RegExp(r'^0+(?=\d)'), '');
  final f = fracao.replaceFirst(RegExp(r'0+$'), '');
  return f.isEmpty ? (i.isEmpty ? '0' : i) : '${i.isEmpty ? '0' : i}.$f';
}
