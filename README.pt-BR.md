# sarau

*[Read in English](README.md)*

Player de música para o terminal, feito em Python com curses e usando o [mpv](https://mpv.io) para tocar.
Ele toca as músicas de uma pasta e organiza tudo sozinho por banda e álbum. Também mostra a capa e a letra
sincronizada, e baixa músicas do YouTube (pelo [yt-dlp](https://github.com/yt-dlp/yt-dlp)).

A interface vem em inglês. Para usar em português, rode uma vez:

```sh
sarau --lang pt
```

A escolha fica salva. Para voltar ao inglês, use `sarau --lang en`.

![O sarau tocando uma música, com a capa do álbum, a letra sincronizada, as barras de áudio e a fila](docs/screenshot-queue.png)

<sub>As músicas da imagem têm licença livre — veja os [créditos da imagem](#créditos-da-imagem).</sub>

## O que ele faz

- **Fila, faixas, bandas e álbuns.** Você cria suas faixas (playlists). As bandas e os álbuns são montados a
  partir das tags dos arquivos ou do [MusicBrainz](https://musicbrainz.org), e os álbuns tocam na ordem do disco.
- **Capa do álbum.** No Konsole, kitty, WezTerm e Ghostty, a capa aparece como imagem de verdade. Nos outros
  terminais e no tmux, ela é desenhada com caracteres. As capas vêm do [Cover Art Archive](https://coverartarchive.org).
- **Letras** do [LRCLIB](https://lrclib.net), em estilo karaokê quando a letra tem os tempos. Dá para
  escrever, ajustar o atraso e sincronizar à mão.
- **Barras de áudio** que acompanham a música, dos graves aos agudos.
- **Animações no lugar da fila** (`V`) que seguem a própria música, suas frequências e suas batidas, desenhadas em
  pontos de meio-tom (`e` troca o efeito).
- **Continua de onde parou.** O sarau lembra a ordem de cada fila (embaralhada também) e a música e o segundo
  em que você estava. Ao abrir de novo, essa fila está lá, pausada no mesmo momento, pronta para continuar. Voltar
  para uma fila com o sarau aberto também continua de onde ela parou (`-a` começa um embaralhamento novo).
- **Estatísticas de escuta:** a aba Estatísticas mostra quantas horas você já passou ouvindo música (no total, por ano e por mês,
  inclusive os passados) e as músicas, bandas e álbuns que você mais ouviu em cada período. Barras mostram uma
  retrospectiva, ano a ano ou mês a mês: `p` alterna entre total, ano e mês, e `[`/`]` voltam e avançam. Só conta o tempo em que a música está tocando (pausa e pulo para a frente não contam).
- **Controles de mídia:** as teclas de mídia, os botões do fone sem fio e o controle de mídia da barra de tarefas e
  da tela de bloqueio (com a capa do álbum) controlam o sarau, como qualquer outro player.
- **Downloads** (do YouTube, pelo yt-dlp): uma música por vez, ou um álbum inteiro. No álbum inteiro, só as músicas que você
  ainda não tem são baixadas.
- **Exportar e importar listas** em texto, para levar suas músicas e faixas para outro computador.
- **Backup de tudo** num único arquivo (faixas, estatísticas, letras, capas, onde cada fila parou e, se você
  quiser, as próprias músicas), para restaurar em outro computador.
- **Comandos sem fechar o sarau:** aperte `:` e digite `export`, `import`, `backup`, `restore` ou `lang`, igual à
  linha de comando (veja [Comandos dentro do sarau](#comandos-dentro-do-sarau)).
- Filtro, seleção de várias músicas, exclusão para a lixeira e suporte a mouse.

## Instalação

Funciona em qualquer Linux com Python 3.9 ou mais novo.

```sh
git clone https://github.com/VictorVinicius2004/sarau.git
cd sarau
./install.sh
```

O `install.sh` reconhece o gerenciador de pacotes (pacman, apt, dnf, zypper, xbps, apk ou emerge) e pergunta
antes de instalar as dependências com `sudo`. Depois ele copia o `sarau` para `~/.local/bin`, sem precisar de
root para isso. No Debian e no Ubuntu, o yt-dlp dos repositórios costuma estar velho demais para o YouTube atual,
então o instalador oferece baixar a versão oficial para `~/.local/bin`. Essa versão o próprio `sarau` atualiza
quando o YouTube muda.

| Opção | O que faz |
|---|---|
| `--link` | cria um link em vez de copiar (para quem mexe no código e atualiza com `git pull`) |
| `--no-deps` | só instala o `sarau` |
| `--dry-run` | mostra o que faria, sem mudar nada |
| `-y` | não pergunta nada |
| `--uninstall` | remove só o comando `sarau` (para remover os dados também, veja [Desinstalar](#desinstalar)) |

### Dependências

| Programa | Para quê | Obrigatório? |
|---|---|---|
| **mpv** | tocar as músicas | sim |
| **ffmpeg** (ffprobe) | duração das músicas, barras de áudio e animações | não |
| **yt-dlp** | baixar do YouTube | não |
| **Pillow** | capas dos álbuns | não |
| **numpy** | barras de áudio e animações | não |
| **dbus-python** e **PyGObject** | teclas de mídia, botões do fone, controles da barra de tarefas e da tela de bloqueio | não |

Sem um programa opcional, só o recurso que depende dele fica desligado.

## Começando

1. **Instale** (veja acima) e abra um terminal.
2. **Rode `sarau`.** Na primeira vez, ele pergunta onde fica a sua pasta de músicas. Aperte Enter para usar a
   sugerida ou digite outro caminho.
3. **Arrume músicas.** Se a pasta já tem músicas, elas aparecem na hora, organizadas por banda e álbum. Se ela
   estiver vazia, o sarau abre na aba Baixar: aperte `/` para buscar uma música, ou `A` para baixar um álbum
   inteiro, e aperte Enter num resultado.
4. **Toque.** Nas abas Faixas, Bandas ou Álbuns, escolha com `↑`/`↓` e aperte Enter. `espaço` pausa, `n` e `p`
   vão para a próxima e a anterior.
5. **Crie uma faixa.** Na fila, marque músicas com `m` e aperte `a` para pôr numa faixa nova ou já existente.
6. **Veja a letra.** Aperte `l` enquanto uma música toca. Se ela ainda não tiver letra, aperte `b` para buscar.
7. **Precisa de ajuda?** Aperte `?` em qualquer aba para ver todos os atalhos dela. `q` sai.

(Os nomes das abas e os atalhos acima são os da interface em português, depois de `sarau --lang pt`.)

## Primeira abertura

O `sarau` não tem uma pasta de músicas fixa. Na primeira vez que você abre, ele pergunta qual pasta usar (ele
sugere a pasta de músicas do sistema, como `~/Músicas`; aperte Enter para aceitar ou digite outro caminho). A pasta
é criada se não existir, e a escolha fica salva.

Não precisa ter nenhuma música para começar: com a pasta vazia, o `sarau` abre na aba Baixar, onde dá para buscar
uma música (`/`) ou baixar um álbum inteiro (`A`). Também dá para encher a pasta com uma lista, usando
`sarau --import ARQUIVO`.

Para escolher ou trocar a pasta de músicas pela linha de comando:

```sh
sarau --music-dir ~/Músicas   # define a pasta padrão (fica salva) e abre o sarau
sarau ~/OutraPasta            # usa outra pasta só desta vez
```

Se você passar uma pasta antes de ter escolhido alguma, ela vira a padrão.

## Uso

```sh
sarau                       # abre a sua pasta de músicas onde você parou, pausada (na primeira vez, na aba Faixas)
sarau ~/OutraPasta          # outra pasta, só desta vez
sarau -f "Minha faixa"      # já começa tocando uma faixa
sarau -b "josh wood"        # só um artista (basta parte do nome)
sarau -l "the slip"         # só um álbum
sarau -a                    # modo aleatório
```

Dentro do programa, aperte **`?`** para ver todos os atalhos da aba atual. Os principais:

| Tecla | O que faz |
|---|---|
| `Tab` / `Shift+Tab` | troca de aba (Fila, Faixas, Bandas, Álbuns, Estatísticas, Baixar) |
| `Enter` | toca a música, faixa, banda ou álbum selecionado |
| `espaço`, `n`, `p` | pausa, próxima, anterior |
| `/` | filtra a fila |
| `m` / `M` | marca uma música / todas as visíveis |
| `a` | adiciona as marcadas a uma faixa |
| `a` (nas abas Faixas, Bandas ou Álbuns) | põe a faixa, banda ou álbum no fim da fila, sem mudar nenhuma faixa |
| `x` | tira a música da faixa (as marcadas com `+`, só adicionadas à fila, apenas saem da fila) |
| `Del` | manda as marcadas para a lixeira |
| `l`, `b`, `t` | mostra a letra, busca a letra, sincroniza à mão |
| `y` | busca uma música no YouTube |
| `A` (na aba Baixar) | baixa um álbum inteiro |
| `:` | digita um comando: export, import, backup, restore… (veja abaixo) |
| `q` | sai |

### Exportar e importar

```sh
sarau --export all -o musicas.txt         # todas as músicas ("tudo" também vale)
sarau --export "Minha faixa" -o faixa.txt # uma faixa, um álbum ou uma banda
sarau --import musicas.txt                # baixa as que faltam e cria ou completa as faixas
sarau --export "Minha faixa" -o estudo --with-songs   # uma pasta "estudo" com estudo.txt e os arquivos de música
```

Por padrão o export é só o arquivo de texto. Com `--with-songs` ele vira uma pasta com a lista e uma cópia do arquivo
de cada música (exportar de novo na mesma pasta só copia o que mudou). Ao importar essa lista, neste ou em outro
computador, as músicas são copiadas da pasta em vez de baixadas; as que não estiverem lá são baixadas como sempre.

O arquivo tem uma música por linha. O álbum e a duração são opcionais, então dá para escrever a lista à mão:

```
# playlist: Música Livre
Nine Inch Nails - The Slip - Discipline [4:19]
Brad Sucks - Making Me Nervous
```

As linhas que vêm depois de `# playlist: Nome` vão para essa faixa (arquivos antigos, com `# faixa:`, também
valem). As outras linhas que começam com `#` são ignoradas. Com o sarau aberto, importe dentro dele com
`:import ARQUIVO` (veja [Comandos dentro do sarau](#comandos-dentro-do-sarau)).

### Backup

```sh
sarau --backup                             # tudo o que o sarau salvou, em sarau-backup-DATA.tar.gz
sarau --backup ~/backup.tar --with-songs   # junto com os arquivos de música (fica do tamanho da pasta)
sarau --restore ~/backup.tar               # coloca tudo de volta na pasta de músicas padrão
```

O backup tem as faixas, a ordem das músicas, a banda e o álbum de cada música, as estatísticas de escuta, onde
cada fila parou, as letras e as capas. Com `--with-songs`, também tem os arquivos de música.

O `--restore` precisa de uma pasta de músicas padrão. Num computador novo, escolha antes com
`sarau --music-dir PASTA`. Nada do que já existe é sobrescrito: músicas e letras que já estão lá ficam como estão,
faixas com o mesmo nome ganham as músicas que faltam e as estatísticas são somadas sem repetir (restaurar o mesmo
backup duas vezes não conta nada em dobro). Um backup sem as músicas só as encontra se elas estiverem na pasta
com os mesmos nomes. Para as que não estão, o sarau oferece baixá-las do YouTube (pelo yt-dlp): cada uma vai para o
caminho que tinha, em `.mp3`, e volta para as suas faixas, no mesmo lugar, com banda, álbum e letra. Com o sarau aberto, restaure dentro dele com `:restore ARQUIVO`.

### Comandos dentro do sarau

Não precisa fechar o sarau para exportar, importar, fazer backup ou restaurar. Aperte `:` em qualquer aba e digite
o comando, como na linha de comando:

```
:export all -o musicas.txt          todas as músicas (ou uma faixa, um álbum ou uma banda)
:export Minha faixa -o faixa.txt    as aspas são opcionais
:export Minha faixa --with-songs    uma pasta com a lista e os arquivos de música
:import musicas.txt                 as que faltam entram na fila de downloads e as faixas se completam conforme chegam
:backup ~/backup.tar --with-songs
:restore ~/backup.tar               na pasta de músicas aberta
:lang pt                            o idioma da próxima vez que o sarau abrir
:help                               lista os comandos
```

`Tab` completa o comando e os nomes de arquivo, e `Esc` cancela. Caminhos relativos partem da pasta de onde você
abriu o sarau. Backup e restauração rodam em segundo plano, então a música continua tocando, e o resultado aparece
numa janela quando terminam. Dentro do sarau, o `:backup` também leva o que só estava na memória (onde a fila está
agora e as estatísticas mais recentes), e o `:restore` vai direto para o sarau aberto: as faixas e músicas
restauradas aparecem na hora. Sem `-o`, o `:export` salva em `NOME.txt` (ou, com `--with-songs`, na pasta `NOME`).

## Idiomas

Para trocar o idioma, use `sarau --lang pt`, `sarau --lang en` ou veja os instalados com `sarau --lang list`.
A variável `SARAU_LANG` também funciona. Para criar uma tradução nova, veja a seção
[Adding a language](README.md#adding-a-language) do README em inglês.

## Desinstalar

```sh
sarau --uninstall --dry-run   # mostra o que seria apagado, sem apagar nada
sarau --uninstall             # remove o sarau e tudo o que ele criou (pergunta antes de apagar)
```

O `--uninstall` remove o comando `sarau`, as traduções, as faixas, as letras salvas, as capas dos álbuns e as
configurações. **Os seus arquivos de música nunca são apagados.** Se você roda o programa de um `git clone`, a pasta
do código-fonte também fica. Para manter partes disso:

| Opção | O que mantém |
|---|---|
| `--keep-playlists` | as faixas, a ordem das músicas e a banda/álbum de cada música |
| `--keep-lyrics` | as letras salvas |
| `--keep-covers` | as capas baixadas |
| `--keep-settings` | o idioma e a pasta de músicas |
| `--keep-program` | o próprio comando `sarau` (para só zerar os dados) |

O yt-dlp é um programa à parte, então ele fica, a não ser que você acrescente `--remove-yt-dlp` (isso só remove o de
`~/.local/bin`, nunca um pacote do sistema). Os programas instalados pelo gerenciador de pacotes (mpv, ffmpeg…) não
são tocados. `-y` pula a confirmação.

## Onde ficam os dados

Faixas, banda e álbum de cada música, estatísticas de escuta (`stats.json`), letras e capas ficam em `~/.local/share/sarau/` (ou em
`$XDG_DATA_HOME/sarau/`). Os arquivos de música são renomeados para `Banda - Álbum - Música.mp3`.

A pasta de músicas e o idioma ficam salvos em `~/.config/sarau/config.json`. Para trocar a pasta de músicas, use
`sarau --music-dir PASTA`.

## Desenvolvimento

Os testes usam só a biblioteca padrão do Python e nunca mexem nos seus dados reais nem acessam a internet:

```sh
python3 -m unittest discover -s tests
```

## Aviso

O `sarau` não hospeda nem distribui música nenhuma. Para baixar, ele usa o yt-dlp, um programa à parte.
Baixar conteúdo do YouTube pode ir contra os termos de uso do site e contra direitos autorais. Use o download
só com conteúdo que você tem direito de baixar. A responsabilidade pelo uso é de quem usa.

## Créditos da imagem

A imagem mostra músicas com licença livre, do [Internet Archive](https://archive.org):

- Nine Inch Nails — *The Slip* ([CC BY-NC-SA 3.0 US](https://creativecommons.org/licenses/by-nc-sa/3.0/us/))
- Josh Woodward — *The Wake* ([CC BY 3.0](https://creativecommons.org/licenses/by/3.0/))
- Kimiko Ishizaka — *The Open Goldberg Variations* ([CC0](https://creativecommons.org/publicdomain/zero/1.0/))
- Brad Sucks — *Out of It* ([CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/))

**O `sarau` foi desenvolvido com oClaude.**

## Licença

[MIT](LICENSE)
