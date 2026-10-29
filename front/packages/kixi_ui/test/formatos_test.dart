import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_ui/kixi_ui.dart';

void main() {
  test('formata cêntimos em Kz pt-AO', () {
    expect(formatarKz(148500000), '1.485.000,00 Kz');
    expect(formatarKz(1050), '10,50 Kz');
    expect(formatarKz(0), '0,00 Kz');
    expect(formatarKz(-225000), '-2.250,00 Kz');
  });

  test('formata datas dd/mm/aaaa', () {
    expect(formatarData(DateTime(2026, 11, 5)), '05/11/2026');
  });
}
