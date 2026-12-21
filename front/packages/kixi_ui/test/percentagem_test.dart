import 'package:flutter_test/flutter_test.dart';
import 'package:kixi_ui/kixi_ui.dart';

void main() {
  test('formatarPercentagem desloca a vírgula sem double', () {
    expect(formatarPercentagem('0.01'), '1%');
    expect(formatarPercentagem('0.012'), '1,2%');
    expect(formatarPercentagem('0.70'), '70%');
    expect(formatarPercentagem('0.14'), '14%');
    expect(formatarPercentagem('1'), '100%');
    expect(formatarPercentagem('0.0001'), '0,01%');
    expect(formatarPercentagem('0'), '0%');
  });

  test('lerPercentagem devolve a fração em texto', () {
    expect(lerPercentagem('1'), '0.01');
    expect(lerPercentagem('1,2'), '0.012');
    expect(lerPercentagem('1.2%'), '0.012');
    expect(lerPercentagem('70'), '0.7');
    expect(lerPercentagem('100'), '1');
    expect(lerPercentagem('0,01'), '0.0001');
    expect(lerPercentagem('0'), '0');
    expect(lerPercentagem('abc'), isNull);
    expect(lerPercentagem('1,1234567'), isNull);
  });
}
