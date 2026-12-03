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

URL da API: `--dart-define=KIXI_API_URL=https://staging.kixicapital.ao` (por omissão `http://localhost:8000`),
em debug e no Android/iOS. **Na web em release a API é sempre a própria origem** (`Uri.base.origin`, o
proxy encaminha `/api/*`): um build web de release com `KIXI_API_URL` falha no arranque. É isso que
isola o cookie da sessão entre as 3 apps.

## Convenções

- Uma pasta por funcionalidade em `lib/features/<nome>/`; cada ecrã por implementar mostra os RF que cobre.
- Estado com Riverpod; navegação com go_router (`lib/router.dart`).
- Valores monetários chegam em cêntimos (`int`) e só se formatam na UI com `formatarKz`.
  Nunca fazer contas de dinheiro com `double`.
- Escritas financeiras usam `ClienteApi.enviar(..., financeiro: true)`, que envia `Idempotency-Key`.
- Tokens só em `flutter_secure_storage`. Nada de dados pessoais em logs.
- Textos sem linguagem de investimento: a kixikila é poupança coletiva rotativa (sem "rendimento" nem "desempenho").

## Sessão na web

Na web, o refresh token vive num cookie `__Host-kixi_refresh` (`HttpOnly; Secure;
SameSite=Strict; Path=/`, sem `Domain`; em dev, com o backend em modo inseguro, `kixi_refresh`)
posto pelo backend; a app nunca o vê nem o guarda, e o token de acesso fica
só em memória. Os pedidos a `/auth/*` levam `X-Kixi-Cliente: web` e vão com credenciais;
`/auth/refresh` e `/auth/sair` vão sem corpo. Ao recarregar a página a sessão volta por
`/auth/refresh`. Os separadores renovam um de cada vez (Web Locks API, `navigator.locks`):
dois refresh em paralelo com o mesmo cookie terminariam a sessão. O contrato está isolado em `packages/kixi_core/lib/src/auth/contrato_sessao_web.dart`.
No Android e no iOS nada muda (refresh no corpo e no armazenamento seguro).

## Ícones

Gerados a partir de `docs/identidade/logos/kixi-icone-app.svg` (e dos SVG do símbolo para o
ícone adaptativo do Android), rasterizados pelo próprio Flutter (`flutter_svg`), sem ferramentas
externas:

```bash
cd packages/kixi_ui
flutter test tool/gerar_icones.dart
```

Substitui os mipmaps e o ícone adaptativo do Android (fundo em gradiente `KixiCores.marinho800`
→ `marinho900`, símbolo em primeiro plano e camada monocromática), o `AppIcon` do iOS (sem
transparência) e o `favicon.png` e `icons/Icon-*.png` das 3 apps web. Volta a correr sempre que
o SVG oficial mudar.

## Assinatura do Android (release)

O `flutter build apk --release` / `appbundle --release` da `kixi_app` exige a chave de release,
por variáveis de ambiente (preferível na CI, a partir do Vault):

| Variável | O quê |
| --- | --- |
| `KIXI_ANDROID_KEYSTORE` | Caminho do `.jks` (absoluto ou relativo a `apps/kixi_app/android/`) |
| `KIXI_ANDROID_KEYSTORE_SENHA` | Senha do keystore |
| `KIXI_ANDROID_CHAVE_ALIAS` | Alias da chave |
| `KIXI_ANDROID_CHAVE_SENHA` | Senha da chave |

Em alternativa, `apps/kixi_app/android/key.properties` (`storeFile`, `storePassword`, `keyAlias`,
`keyPassword`). Esse ficheiro e os `*.jks`/`*.keystore` estão no `.gitignore` e nunca vão para o git.
Sem a chave, o build de release falha. Só a CI do MobSF usa `KIXI_ASSINATURA_DEBUG=1`, que assina
com a chave de debug e avisa: esse APK serve para análise e nunca se publica. Para correr em release
localmente sem a chave: `KIXI_ASSINATURA_DEBUG=1 flutter run --release`.
