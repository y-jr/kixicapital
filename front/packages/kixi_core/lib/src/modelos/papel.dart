/// Perfis de acesso (secção 3 dos requisitos). Espelha `kixi.core.security.Papel`.
enum Papel {
  participante('participante'),
  bancoAnalista('banco_analista'),
  bancoSupervisor('banco_supervisor'),
  kixiOperador('kixi_operador'),
  kixiFinanceiro('kixi_financeiro'),
  kixiCompliance('kixi_compliance');

  const Papel(this.valor);

  final String valor;

  static Papel deValor(String valor) =>
      values.firstWhere((p) => p.valor == valor);
}
