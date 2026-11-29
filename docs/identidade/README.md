# Identidade visual — Kixi Capital

Extraída de `KIXI CAPITA 1.1.pdf` (apresentação de 23 páginas):
- o logótipo vem do raster da página 1;
- as cores e os motivos vêm das páginas da apresentação;
- a tipografia e os padrões de interface vêm do protótipo (páginas 11 a 18).

Figma: [Kixi Capital — Mockups do MVP](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD). A secção “Marca · componentes” da página 01 tem as variantes como componentes.

## Logótipo

| Ficheiro | Uso |
| --- | --- |
| `logos/kixi-logo.svg` | Principal, sobre fundos claros |
| `logos/kixi-logo-negativo.svg` | Fundos marinho (#031448, #001F5F) e gradiente hero |
| `logos/kixi-logo-branco.svg` / `kixi-logo-marinho.svg` | Monocromáticos (fotografia, cor, impressão a uma cor) |
| `logos/kixi-simbolo*.svg` | Só o símbolo (ícones, cabeçalhos compactos) |
| `logos/kixi-logo-vertical*.svg` | Composição vertical |
| `logos/kixi-icone-app.svg` | Ícone da aplicação, 1024 × 1024 |

**Regras propostas** (não constam do PDF). Altura mínima de 24 px no digital e 10 mm em impressão. A área de proteção é o dobro da altura do ponto do “i”. Não deformar, rodar nem recolorir o símbolo.

**Assinatura.** O raster original inclui a assinatura “Investe hoje. Constrói o teu futuro.”. Não foi recriada, por duas razões:
- a apresentação usa sempre o logótipo sem ela;
- o texto contraria o posicionamento acordado no inquérito (“poupança coletiva rotativa, não investimento”).

### Como foi vetorizado

O original é um JPEG de 1126 × 435 px gerado em raster, com artefactos de compressão. O processo está em `src/`:

```bash
python docs/identidade/src/vetorizar.py   # raster → logos/medidas.json (caminhos, cores, gradientes)
python docs/identidade/src/logos.py       # medidas.json → todas as variantes SVG
```

1. **Tinta.** Calcula-se 255 − min(R, G, B), em que o fundo branco vale 0 e o marinho, o teal e o verde valem cerca de 0,96. Aplica-se um desfoque gaussiano leve para remover o ruído de JPEG e uma ampliação bicúbica de 4×.
2. **Contornos.** Extraem-se à meia intensidade com precisão subpixel (contourpy).
3. **Curvas.** Detetam-se os cantos verdadeiros e ajustam-se Bézier cúbicas pelo algoritmo de Schneider, com erro máximo de 0,3 px. Os troços retos ficam como linhas.
4. **Regularização.** Os pontos dos “i” passam a círculos perfeitos e as 3 barras a retângulos arredondados com largura, passo e base iguais (o original tinha a segunda barra inclinada).
5. **Cor.** As cores são medianas do original. Os gradientes da lâmina e da seta são ajustados por procura da direção que minimiza o erro de reconstrução. A haste é uma camada marinho própria, porque no original o gradiente corre só ao longo da lâmina.

**Fidelidade face ao original:**
- sobreposição da forma (IoU) de 0,985;
- erro médio de cor dos gradientes de 3,6 em 255 na lâmina e de 3,5 na seta (`erro_medio_rgb` em `logos/medidas.json`).

As diferenças restantes são de 1 píxel de antialiasing e as regularizações intencionais acima.

## Cor

| Token | Hex | Origem → função |
| --- | --- | --- |
| Marinho 950 | `#051539` | “Kixi” e haste do logótipo → texto, logótipo |
| Marinho 900 | `#031448` | Barra lateral do protótipo → navegação |
| Marinho 800 | `#001F5F` | Fundo das páginas da apresentação → fundos de marca |
| Marinho 700 | `#112A62` | Item ativo do protótipo |
| Verde 700 | `#06736A` | Fim do gradiente do separador → botões (texto branco AA 5,7:1), valores positivos |
| Verde 600 | `#09966F` | Botão “Abrir conta” do protótipo e fim da pílula |
| Verde 500 | `#0AA972` | Barras e “Capital” do logótipo → marca, gráficos |
| Menta 400 | `#21C492` | Título do protótipo sobre marinho → destaque em fundo escuro |
| Teal 600 | `#0D676F` | Início do gradiente da seta |
| Verde 50 | `#D6F5E6` | Etiquetas de variação do protótipo → estados positivos |
| Gelo | `#E7EDFC` | Fundo dos ícones do protótipo → informação, ícones |
| Celeste | `#3EAFE1` | Facetas das páginas brancas → decoração |
| Fundo | `#F6FAFD` | Fundo do protótipo |

**Gradientes:**

| Gradiente | Cores | Uso |
| --- | --- | --- |
| Marca | `#002861 → #09966F` | Etiquetas e pílulas da apresentação |
| Hero | `#001C5B → #00386D → #005E77` | Hero do protótipo |
| Botão | `#07866B → #06736A` | Botão primário |
| Destaque | `#1DBF8A → #0AA972 → #08916E` | Indicadores em destaque |

## Tipografia

- **Interface:** Plus Jakarta Sans (a do protótipo), em Regular 400, SemiBold 600, Bold 700 e ExtraBold 800.
- **Escala:**

  | Nível | Tamanho · peso |
  | --- | --- |
  | Display | 32 · 800 |
  | Título | 24 · 800 |
  | Secção | 16 · 700 |
  | Corpo | 14 · 400 |
  | Rótulos | 11,5 · 600, em maiúsculas com espaçamento de 0,08 em |

- **Títulos da apresentação:** a apresentação usa Arial Black, que aqui é substituída por Plus Jakarta Sans ExtraBold em maiúsculas. Tem o mesmo peso visual e está disponível no Figma e em Flutter.
- **Logótipo:** desenhado como forma. Nunca recriar o logótipo com uma fonte.

## Motivos (da apresentação)

- **Etiqueta numerada:** “1 ●—” seguido de uma caixa com o gradiente da marca, contorno branco e texto em maiúsculas.
- **Pílula da marca:** como “PROJETO TECNOLÓGICO”.
- **Separador numerado:** losango verde com sombra, usado no canto das páginas. Na app marca os passos do registo e as posições do sorteio.
- **Facetas diagonais translúcidas:** no canto superior. Versão celeste para fundos brancos.
- **Montanhas:** triângulos sobrepostos no canto inferior direito, com o da frente em gradiente verde.

Estão implementados em `docs/mockups/src/kixi.css` e `construir.py`.

## No código Flutter

Os mesmos tokens estão em `front/packages/kixi_ui/lib/src/tema.dart`:

| Classe | Conteúdo |
| --- | --- |
| `KixiCores` | Paleta |
| `KixiGradientes` | Gradientes |
| `KixiTema` | Temas claro e escuro |

O tema claro e o escuro seguem estas regras:
- **Botões:** verde 700 com texto branco.
- **Estados selecionados e positivos:** verde 50.
- **Navegação lateral:** marinho 900, com o item ativo em marinho 700 e o ícone em menta.
- **Cartões:** brancos, com contorno e raio de 16.
- **Tipografia:** a escala acima.

Os contrastes AA (RNF-17) são verificados em `test/tema_test.dart`.

A Plus Jakarta Sans está empacotada em `front/packages/kixi_ui/fonts/`:
- pesos 400, 500, 600, 700 e 800;
- licença SIL OFL 1.1, em `OFL.txt`;
- origem: [tokotype/PlusJakartaSans](https://github.com/tokotype/PlusJakartaSans).

Nas apps, a família chama-se `packages/kixi_ui/PlusJakartaSans` (`KixiTema.fonte`). As pré-visualizações HTML dos mockups carregam os mesmos ficheiros por `@font-face` em `kixi.css`.

## Não vetorizado

- **Logótipo Quiocamba Business** (página 3): é da empresa e não do produto, e não é usado nos ecrãs. O raster está em `origem/quiocamba-logo-origem.png`.
- **Selo “KiXi CAPITAL”** das ilustrações 3D (páginas 10 e 23): faz parte de uma imagem gerada e tem pouca resolução no original.
