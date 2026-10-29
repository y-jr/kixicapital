# Kixi Capital — frontend

Monorepo Flutter (pub workspace + Melos) com 3 apps e 2 pacotes partilhados
(secção 9.3 de [`docs/requisitos-mvp.md`](../docs/requisitos-mvp.md)).

| Pasta | Plataformas | Público |
| --- | --- | --- |
| `apps/kixi_app` | Web, Android, iOS | Participantes |
| `apps/kixi_banco` | Web | Analistas e supervisores do banco |
| `apps/kixi_backoffice` | Web | Equipa Kixi |
| `packages/kixi_core` | — | Cliente da API (Dio), sessão segura, modelos, providers Riverpod |
| `packages/kixi_ui` | — | Tema, `KixiShell`, componentes, `formatarKz` (pt-AO) |

## Comandos

```bash
flutter pub get                      # resolve o workspace inteiro
dart run melos analyze
dart run melos test
dart run melos run:app               # http://localhost:8080
dart run melos run:banco             # http://localhost:8081
dart run melos run:backoffice        # http://localhost:8082
```

URL da API: `--dart-define=KIXI_API_URL=https://staging.kixicapital.ao` (por omissão `http://localhost:8000`).

## Convenções

- Uma pasta por funcionalidade em `lib/features/<nome>/`; cada ecrã por implementar mostra os RF que cobre.
- Estado com Riverpod; navegação com go_router (`lib/router.dart`).
- Valores monetários chegam em cêntimos (`int`) e só se formatam na UI com `formatarKz`.
  Nunca fazer contas de dinheiro com `double`.
- Escritas financeiras usam `ClienteApi.enviar(..., financeiro: true)`, que envia `Idempotency-Key`.
- Tokens só em `flutter_secure_storage`. Nada de dados pessoais em logs.
- Textos sem linguagem de investimento: a kixikila é poupança coletiva rotativa (sem "rendimento" nem "desempenho").
