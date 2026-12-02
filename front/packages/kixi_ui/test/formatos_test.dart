import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_ui/kixi_ui.dart';

void main() {
  test('formata cêntimos em Kz pt-AO', () {
    expect(formatarKz(148500000), '1.485.000,00 Kz');
    expect(formatarKz(1050), '10,50 Kz');
    expect(formatarKz(0), '0,00 Kz');
    expect(formatarKz(-225000), '-2.250,00 Kz');
  });

  test('formata inteiros com separador de milhares', () {
    expect(formatarInteiro(0), '0');
    expect(formatarInteiro(999), '999');
    expect(formatarInteiro(1234567), '1.234.567');
    expect(formatarInteiro(-1500), '-1.500');
  });

  test('formata datas dd/mm/aaaa', () {
    expect(formatarData(DateTime(2026, 11, 5)), '05/11/2026');
  });

  test('lê valores em Kz para cêntimos, sem double', () {
    expect(lerKz('850.000,00'), 85000000);
    expect(lerKz('850000'), 85000000);
    expect(lerKz('1.234,5 Kz'), 123450);
    expect(lerKz('12,345'), isNull);
    expect(lerKz('abc'), isNull);
    expect(lerKz(''), isNull);
  });

  test('capacidade do B04: 850.000 Kz a 30/40/50 %', () {
    expect(aplicarPercentagem(85000000, '0.30'), 25500000);
    expect(aplicarPercentagem(85000000, '0.40'), 34000000);
    expect(aplicarPercentagem(85000000, '0.50'), 42500000);
    // meio para cima ao cêntimo (regra 6.1): 1 cêntimo × 0,5 = 0,5 -> 1
    expect(aplicarPercentagem(1, '0.5'), 1);
    expect(aplicarPercentagem(3, '0.30'), 1);
  });

  test('meses dos ecrãs 09 e 10', () {
    expect(formatarMesAno(DateTime(2026, 12)), 'Dezembro 2026');
    expect(formatarMesAno(DateTime(2027, 2), curto: true), 'Fev 2027');
    expect(mesDaPosicao(DateTime(2026, 12), 3), DateTime(2027, 2));
  });
}
