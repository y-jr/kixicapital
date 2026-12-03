// Verifica, num Chromium real, que a app web Flutter arranca com a CSP do Caddy de produção
// (infra/caddy/Caddyfile) sem nenhuma violação e sem pedidos a outras origens (o CanvasKit e
// as fontes têm de vir da própria origem: build com --no-web-resources-cdn; a API também:
// build sem --dart-define=KIXI_API_URL).
//
// Corre na imagem do Playwright, na rede do DAST:
//   docker run --rm --network kixi-dast_borda -v "$PWD/infra/ci:/ci:ro" -w /tmp \
//     mcr.microsoft.com/playwright:v1.65.2-noble \
//     sh -c "npm i -s --no-save playwright@1.65.2 && cp /ci/verificar-csp.mjs . && node verificar-csp.mjs https://app.kixi.test/"
// Sai com 1 se houver violações da CSP, pedidos a terceiros ou se a app não desenhar nada.
import { chromium } from 'playwright';

const url = process.argv[2] ?? 'https://app.kixi.test/';
const origem = new URL(url).origin;
const violacoes = [];
const externos = [];
const erros = [];

const browser = await chromium.launch();
const contexto = await browser.newContext({ ignoreHTTPSErrors: true }); // TLS interno do Caddy
const pagina = await contexto.newPage();

await pagina.exposeFunction('kixiViolacao', (v) => violacoes.push(v));
await pagina.addInitScript(() => {
  document.addEventListener('securitypolicyviolation', (e) =>
    window.kixiViolacao(`${e.violatedDirective} bloqueou ${e.blockedURI || '(inline)'}`));
});
pagina.on('console', (m) => {
  if (m.type() === 'error') erros.push(m.text());
  if (/Content Security Policy/i.test(m.text())) violacoes.push(m.text());
});
pagina.on('request', (r) => {
  const u = new URL(r.url());
  // Nada fora da própria origem, nem a API noutro domínio (*.kixi.test incluído): a app
  // chama a API em <origem>/api/* (build sem KIXI_API_URL; revisão pós-S6, A1).
  if (!['data:', 'blob:'].includes(u.protocol) && u.origin !== origem) {
    externos.push(r.url());
  }
});

await pagina.goto(url, { waitUntil: 'networkidle', timeout: 120_000 });
// O Flutter desenha dentro de <flutter-view> (ou flt-glass-pane nas versões antigas).
const desenhou = await pagina
  .waitForSelector('flutter-view, flt-glass-pane', { timeout: 60_000 })
  .then(() => true, () => false);
await pagina.waitForTimeout(3000);
await browser.close();

console.log(JSON.stringify({ url, desenhou, violacoes, externos, erros }, null, 2));
if (!desenhou || violacoes.length || externos.length) {
  console.error('CSP: FALHOU');
  process.exit(1);
}
console.log('CSP: ok (sem violações nem pedidos a terceiros)');
