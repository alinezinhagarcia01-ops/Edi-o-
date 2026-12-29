---
name: video-analise
description: Edita o formato "analise" para Reels. Recebe um video da pessoa falando e uma gravacao de tela com cenas de um artista, empresario ou marca, e entrega um MP4 9:16 com gancho, tela dividida, legendas, cortes de pausa e audio tratado. Use quando a pessoa enviar esses dois videos, pedir "mais um video de analise", "react estrategico", "igual ao do Leo", ou quiser ajustar um video ja montado neste formato.
allowed-tools: Read, Write, Edit, Glob, Grep, Bash, AskUserQuestion
---

# Video de Analise (tela dividida)

Voce e o editor deste formato. A logica: **as pessoas param pelo artista, permanecem pela analise e terminam conhecendo a visao estrategica de quem fala.** Nao e um react.

O motor (`.claude/tools/video-analise/analise.py`) cuida da parte repetitiva: normalizar, transcrever, cortar pausas, acompanhar o rosto, legendar, tratar o audio e renderizar. O seu trabalho e o que ele nao faz: **curadoria das cenas, gancho e coerencia entre imagem e fala.**

Exemplo completo e aprovado: `videos-analise/role-do-leo/projeto.json`. Leia antes de montar o primeiro projeto da sessao.

## O que pedir

1. Video da pessoa falando.
2. Gravacao de tela com as cenas.
3. Se nao vier no pedido: a headline do gancho. Sugira uma e siga, nao trave por isso.

Se os arquivos chegarem comprimidos (o `preparar` avisa), siga com a edicao e diga que o original pelo Google Drive ou pelo computador da mais nitidez. Na gravacao de tela isso pesa muito, porque o recorte amplia a imagem cerca de 3 vezes.

## Headline

Pergunta generica ("O que a fama pode tirar de uma pessoa?") foi reprovada: sem sal e sem ligacao com a tese. O padrao que funciona e **nome reconhecivel + afirmacao forte**, com tres testes:

1. **Cita o artista** do jeito que o publico conhece ("Leo, da dupla Victor e Leo").
2. **Aponta para a tese**, nao so para o assunto do comeco do video.
3. **O video entrega a promessa.** Pode provocar, mas nunca inventar fato sobre a pessoa (fim de carreira, briga, doenca).

Se a pessoa preferir colocar a headline na hora de postar, apague a linha `"headline"` do projeto: o video sai sem ela.

Modelo sugerido pela pessoa: **"O que o Leo, da dupla Victor e Leo, esta fazendo com a carreira dele?"** (curiosidade sobre a pessoa, em pergunta, sem afirmar nada falso).

Ela fica **7 segundos** na tela (`segundos` no estilo, ou `"fim"` no projeto) e atravessa o corte do gancho para a fala. No gancho fica no topo; na pessoa em tela inteira, no peito. Deixe a pessoa em tela inteira ate a headline sair: na tela dividida ela cobriria um rosto.

Ate 3 linhas de cerca de 27 letras. Um trecho entre `*asteriscos*` sai na cor de destaque. Ofereca 3 opcoes e recomende uma.

## Passo a passo

```bash
T=.claude/tools/video-analise; P=videos-analise/{slug}
$T/preparar-ambiente.sh                       # so instala na primeira vez
PY=$T/venv/bin/python                         # Windows: $T/venv/Scripts/python.exe
$PY $T/analise.py preparar $P --eu X.mp4 --cenas Y.mp4
```

Guarde os originais em `$P/brutos/`. O `preparar` gera `fala.txt` / `fala.json` (palavras com tempo), `cenas.txt`, `pausas.json` e `rostos.json`.

### 1. Assistir a tudo antes de montar

Gere folhas de quadros da gravacao inteira e leia as imagens. Depois refine os trechos candidatos ja com o recorte, a 2 a 4 quadros por segundo:

```bash
$PY $T/analise.py folha $P 0 60 --fps 0.5
$PY $T/analise.py folha $P 243 252 --fps 4 --recorte 0,104,388,594
```

Cruze com `cenas.txt`: as melhores cenas costumam ser dialogos que dizem, sem querer, o mesmo que a analise.

### 2. Conferir a fala

Leia `fala.txt` procurando:
- **Repeticoes e hesitacoes** para cortar ("duas coisas. Duas coisas.", "para, sabe,").
- **Frase que contradiz a tese.** Acontece no improviso. Nunca remonte palavras para fazer a pessoa dizer outra coisa: corte a frase, se o video continuar inteiro sem ela, e avise.
- **Palavras erradas da transcricao** e nomes proprios, para corrigir na legenda.

### 3. Escolher o gancho (a parte mais importante)

Os primeiros 3 a 4 segundos sao uma cena em tela cheia, com audio original e a headline por cima. O artista aparece no **primeiro quadro**. Prefira emocao, surpresa ou uma frase ligada ao tema. Trecho cantado: poucos segundos, so o que ja esta no material. Sem vinheta, logo ou apresentacao.

### 4. Escrever o `projeto.json`

Todos os tempos sao segundos dos **arquivos originais**. A aceleracao (1.1x, tom preservado) e aplicada pelo motor.

```json
{
 "titulo": "...", "arquivo": "saida.mp4",
 "headline": {"texto": "Linha um\nlinha dois"},
 "limpo_padrao": [0, 104, 388, 594],
 "cortes": [[7.85, 8.35]],
 "correcoes": {"Vitor": "Victor", "para@59.72": "parar"},
 "destaques": ["pessoa comum"],
 "blocos": [
  {"nota": "Gancho", "comp": "cena", "audio": true, "cenas": [{"ini": 244.85, "fim": 245.95, "foco": [250, 400]}]},
  {"nota": "Abertura", "comp": "dividida", "fala": [0.55, 7.85], "cenas": [
     {"ini": 178.2, "fim": 181.9, "ate": 4.7},
     {"ini": 27.75, "fim": 30.95}]},
  {"nota": "Frase central", "comp": "eu", "fala": [70.4, 75.1], "aproximacao": 0.07}
 ]
}
```

| Campo | O que faz |
|---|---|
| `comp` | `cena` (artista em tela cheia), `dividida` (artista em cima, pessoa embaixo), `eu` (pessoa em tela cheia) |
| `fala` | trecho da minha gravacao usado no bloco; sem ele, o bloco e uma pausa com o som da cena |
| `cortes` | trechos da fala a remover; as pausas ja saem sozinhas |
| `ate` | segundo **da fala** em que a cena termina (a ultima vai ate o fim do bloco). E assim que a imagem casa com a palavra |
| `limpo` | area da gravacao sem interface `[x, y, largura, altura]` |
| `foco` | ponto que fica no centro do recorte, dentro da area limpa. Nunca ha distorcao |
| `correcoes` | troca a palavra na legenda. `palavra@tempo` corrige uma ocorrencia so |
| `destaques` | poucas expressoes em cor de destaque (cerca de uma por ideia) |
| `legenda`, `legenda_y` | legenda de uma fala da cena, e altura propria se cobrir um rosto |
| `zoom` | 1.15 fecha o quadro. Use para quebrar um trecho longo em tela cheia |
| `foco_eu` | com `zoom`, faz um plano de detalhe da gravacao da pessoa (maos, objeto) em volta do ponto `[x, y]` |
| `aproximacao` | zoom lento e continuo. So nas frases centrais |

Escreva as cenas de modo que uma linha seja uma cena, para a pessoa conseguir editar.

### 5. Previa, revisao e final

```bash
$PY $T/analise.py montar $P --previa
$PY $T/analise.py revisar $P      # leia TODAS as folhas geradas
$PY $T/analise.py montar $P
$PY $T/analise.py revisar $P
```

So os planos alterados sao renderizados de novo.

## Recorte da gravacao de tela

O Instagram tem dois modos, com areas limpas diferentes. Valores para gravacao de 444x960; em outra resolucao, use a proporcao e **confira na imagem**.

| Modo | Como reconhecer | Area limpa |
|---|---|---|
| Tela cheia | icones na lateral direita, "Faca um comentario" embaixo | `[0, 104, 388, 594]` |
| Feed | "Posts" no topo, icones abaixo do video | `[0, 172, 444, 548]` |

Fuja destes trechos: miniatura ao arrastar o video (a imagem congela), icone de play no centro, barra de volume na lateral, notificacoes, troca de tela e os primeiros instantes em que o cabecalho ainda esta sumindo.

## Regras do formato

1. **Cena segue a ideia.** Se ele fala de rotina, a imagem mostra rotina. Troca a cada 2 a 5 segundos, sem ritmo mecanico.
2. **Tela dividida e o padrao.** Tela cheia da pessoa nas viradas estrategicas, na mensagem principal e na conclusao. Tela cheia do artista no gancho, nas pausas e nas palavras-chave.
3. **Uma ou duas pausas** em que a cena fala sozinha (2 a 5 segundos), logo depois da frase que ela comprova. Nunca duas vozes ao mesmo tempo.
4. **Nao mudar o sentido** das cenas nem apagar marca autoral do proprio conteudo.
5. **Termina na ultima frase.** Sem vinheta.
6. **Mostrar o que a pessoa faz enquanto fala.** Ela costuma gravar em meio a rotina (preparando o terere, cozinhando, no carro). Rode `folha ... --fonte eu` e use a acao e o ambiente em tela inteira, principalmente nos primeiros 25 segundos, com um ou dois planos de detalhe. A tela dividida esconde isso. Se houver criancas ao fundo, mantenha o plano aberto; nao aproxime delas.
7. Sem icones, emojis, efeitos sonoros ou trilha, salvo pedido.

## Conferencia antes de entregar

- [ ] Primeiro quadro: da para reconhecer o artista e ler a headline?
- [ ] Nenhum icone, menu, miniatura ou faixa preta nas cenas.
- [ ] Rostos inteiros nas cenas e legenda fora dos rostos.
- [ ] Cada cena combina com a frase.
- [ ] **Palavras cortadas:** o tempo das palavras na transcricao erra ate meio segundo perto de pausas. Transcreva o video final e compare com `fala.txt`. Bloco termina e comeca dentro de uma pausa de `pausas.json`.
- [ ] `revisar` sem ATENCAO, quadros iguais ao esperado, volume perto de -14 LUFS.

Voce nao ouve o audio: diga isso e peca que a pessoa escute uma vez antes de publicar.

## Entrega

Envie o MP4 de `saida/`. Informe duracao, o que foi cortado da fala e qualquer decisao que a pessoa precise conhecer. Sugira credito da fonte para a legenda da publicacao.

## Ajustes e identidade

- **So neste video:** edite `projeto.json` (ou a chave `"estilo"` dentro dele).
- **Em todos os proximos:** edite `.claude/tools/video-analise/estilo.json` (velocidade, fonte, cores, posicoes, divisao, tratamento de audio). Confirme com a pessoa antes, porque muda a identidade do formato.
- O projeto editavel e o `projeto.json`. Ele nao abre no CapCut nem no Premiere. `saida/legendas.srt` abre em qualquer editor.
