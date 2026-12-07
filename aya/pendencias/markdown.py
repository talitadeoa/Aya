"""Backlog em Markdown: **um arquivo por projeto** e ele e a fonte de verdade.

Dois formatos convivem, e o simples continua simples:

```markdown
# aya

- corrigir bug do login
- [x] escrever teste
- ~~item abandonado~~
```

```markdown
# Edicao de video

Descricao livre do projeto (vira o tom do prompt e o resumo na tela).

## Tarefas

- [ ] roteiro [medio] [id:12]
- [x] trilha sonora [alto]
- [ ] animar intro [leve]
```

Formato:

* o nome do arquivo e o projeto (`aya.md` -> `aya`);
* a primeira linha `# titulo` **vence** o nome do arquivo (permite renomear sem
  mover itens: o arquivo continua o mesmo, so o grupo muda);
* `-`/`*`/`+` e `- [ ]` sao item pendente; `- [x]`, `✅` e `~~riscado~~` contam
  como concluido (mesma regra do HTML da Agenda, em ``extract.normalize_item``);
* **nivel de raciocinio** do item: `[off]`, `[leve]`, `[medio]`, `[alto]` (ou
  `tamanho:medio`) saem do texto e viram o nivel que o `pi` recebe em
  ``--thinking``. Sao os mesmos valores de ``agent.thinking``
  (``aya/config/models.py::THINKING_LEVELS``);
* `[id:12]` e o vinculo com a linha do banco, escrito pela Aya (a pessoa nao
  precisa digitar). E o que permite fechar o item no `.md` na conclusao;
* qualquer outra linha (paragrafo, citacao, bloco de codigo) nao vira item: o
  arquivo pode ter contexto em volta da lista. O paragrafo _antes da lista_ e a
  **descricao do projeto** (o que entra no prompt).

A escrita e **cirurgica**: ``append_item`` acrescenta uma linha no fim da
lista, sem reescrever o documento. Reescrever apagaria comentario de quem usa.
"""

from __future__ import annotations

import glob
import re
from dataclasses import dataclass, field
from pathlib import Path

from aya.pendencias.extract import normalize_item

# Marcador de titulo (`# aya`) e de item (`- algo`, `* [x] algo`).
_ITEM_MARKS = ("-", "*", "+")
# Nivel de raciocinio do item (`[medio]`, `[tamanho:alta]`): os valores de
# `THINKING_LEVELS` (`aya/config/models.py`), que e' o que o motor manda ao
# provedor e o que o `pi` recebe em `--thinking`. O nome tecnico da coluna
# continua `size` (schema v14), mas o vocabulario e' este.
_NIVEIS = ("off", "leve", "medio", "alto")
# Vocabulario anterior (`[rapido]`, `[chato]`, `[criativo]`, `[longo]`): nao e'
# escrito nem tem nivel equivalente -- sai do titulo e vira "sem nivel",
# porque um `.md` antigo nao pode vazar a tag no texto do item.
_NIVEIS_LEGADOS = ("rapido", "chato", "criativo", "longo")
# A tag vale com e sem o prefixo (`[medio]`/`[tamanho:medio]`): o prefixo e'
# historico e continua sendo aceito na leitura e reescrito pelo motor.
_SIZE_RE = re.compile(
    r"\[(?:tamanho\s*:\s*)?(" + "|".join(_NIVEIS + _NIVEIS_LEGADOS) + r")\]",
    re.IGNORECASE,
)
# Vinculo com a linha do banco, escrito pela Aya: `[id:12]`.
# Vinculo com a linha do banco. A forma invisivel (`<!-- aya:12 -->`) e a que a
# Aya escreve; `[id:12]` continua valida para arquivo antigo/escrito a mao.
_ID_RE = re.compile(
    r"(?:<!--\s*aya\s*:\s*(\d+)\s*-->|\[\s*id\s*:\s*(\d+)\s*\])", re.IGNORECASE
)


@dataclass
class Documento:
    """Um arquivo do backlog ja interpretado."""

    caminho: Path
    projeto: str
    titulo: str
    itens: list[tuple[str, bool]] = field(default_factory=list)
    # Tamanho declarado por item, na mesma ordem de ``itens`` ("" = sem tag).
    tamanhos: list[str] = field(default_factory=list)
    # Id do banco por item, na mesma ordem (0 = ainda nao vinculado).
    ids: list[int] = field(default_factory=list)
    # Paragrafo antes da lista: o que o projeto e (vai no prompt e na tela).
    descricao: str = ""

    @property
    def page_id(self) -> str:
        """Identidade estavel da fonte: o caminho absoluto do arquivo."""
        return str(self.caminho.resolve())


def _marcadores(corpo: str) -> tuple[str, str, int]:
    """``(texto, nivel, id)`` depois de tirar `[medio]` e `[id:12]`."""
    tamanho = ""
    achado_tamanho = _SIZE_RE.search(corpo)
    if achado_tamanho:
        achado = achado_tamanho.group(1).lower()
        # Tag legada (`[chato]`) sai do titulo e nao vira nivel: o vocabulario
        # do esforco morreu, e inventar equivalencia mentiria sobre o item.
        tamanho = achado if achado in _NIVEIS else ""
        corpo = _SIZE_RE.sub(" ", corpo)
    item_id = 0
    achado_id = _ID_RE.search(corpo)
    if achado_id:
        item_id = int(achado_id.group(1) or achado_id.group(2) or 0)
        corpo = _ID_RE.sub(" ", corpo)
    return " ".join(corpo.split()), tamanho, item_id


def _linhas_itens(texto: str) -> tuple[list[tuple[str, bool]], list[str], list[int]]:
    """Itens ``(texto, concluido)`` e os metadados paralelos das linhas de lista."""
    itens: list[tuple[str, bool]] = []
    tamanhos: list[str] = []
    ids: list[int] = []
    for linha in texto.splitlines():
        limpa = linha.strip()
        if not limpa or limpa.startswith("#"):
            continue
        if not limpa.startswith(_ITEM_MARKS):
            continue
        corpo = limpa[1:].strip()
        if not corpo:
            continue
        corpo, tamanho, item_id = _marcadores(corpo)
        item, concluido = normalize_item(corpo)
        if item:
            itens.append((item, concluido))
            tamanhos.append(tamanho)
            ids.append(item_id)
    return itens, tamanhos, ids


def _titulo(texto: str) -> str:
    for linha in texto.splitlines():
        limpa = linha.strip()
        if limpa.startswith("# "):
            return " ".join(limpa[2:].split())
    return ""


def _descricao(texto: str) -> str:
    """Paragrafos antes da primeira lista: o contexto do projeto.

    Codigo, citacao, titulo e a propria lista ficam de fora: so o texto solto
    conta (o que a pessoa escreveria como "sobre este projeto").
    """
    partes: list[str] = []
    em_codigo = False
    for linha in texto.splitlines():
        limpa = linha.strip()
        if limpa.startswith("```"):
            em_codigo = not em_codigo
            continue
        if em_codigo:
            continue
        if not limpa:
            continue
        if limpa.startswith("#"):
            # Um `## Tarefas` tambem encerra a descricao: o que vem depois e a
            # lista, nao contexto.
            if partes and limpa.startswith("##"):
                break
            continue
        if limpa.startswith(_ITEM_MARKS):
            break
        if limpa.startswith((">", "|", "    ")):
            continue
        partes.append(limpa)
    return "\n\n".join(partes)[:2000]


def interpretar(caminho: Path) -> Documento:
    """Documento do arquivo (projeto = titulo ou nome do arquivo, sem sufixo)."""
    texto = caminho.read_text(encoding="utf-8", errors="replace")
    titulo = _titulo(texto) or caminho.stem
    itens, tamanhos, ids = _linhas_itens(texto)
    return Documento(
        caminho=caminho,
        projeto=titulo,
        titulo=titulo,
        itens=itens,
        tamanhos=tamanhos,
        ids=ids,
        descricao=_descricao(texto),
    )


def _expandir(fontes: list[str], base: Path | None = None) -> list[Path]:
    """Arquivos ``.md`` que as fontes apontam, sem duplicar e em ordem.

    Cada entrada pode ser um arquivo, uma pasta (todos os ``*.md`` dela) ou um
    glob. Caminho relativo resolve contra ``base`` (o diretorio atual do motor).
    """
    raiz = base or Path.cwd()
    vistos: dict[Path, None] = {}
    for fonte in fontes:
        bruto = str(fonte or "").strip()
        if not bruto:
            continue
        alvo = Path(bruto).expanduser()
        if not alvo.is_absolute():
            alvo = raiz / alvo
        candidatos: list[Path] = []
        if any(chave in bruto for chave in "*?["):
            candidatos = [Path(item) for item in sorted(glob.glob(str(alvo)))]
        elif alvo.is_dir():
            candidatos = sorted(alvo.glob("*.md"))
        else:
            candidatos = [alvo]
        for caminho in candidatos:
            if caminho.suffix.lower() != ".md" or not caminho.is_file():
                continue
            vistos.setdefault(caminho.resolve(), None)
    return list(vistos)


def ler_fontes(fontes: list[str], base: Path | None = None) -> list[Documento]:
    """Todos os documentos das fontes configuradas (ordem alfabetica)."""
    return [interpretar(caminho) for caminho in _expandir(fontes, base)]


def arquivo_do_projeto(
    fontes: list[str], projeto: str, base: Path | None = None
) -> Path | None:
    """Arquivo que ja representa este projeto (``None`` = ainda nao existe).

    Procura pelo titulo (`# projeto`) **ou** pelo nome do arquivo: quem mover o
    arquivo para uma pasta nova continua escrevendo no mesmo lugar.
    """
    alvo = " ".join(str(projeto or "").split()).lower()
    if not alvo:
        return None
    documentos = ler_fontes(fontes, base=base)
    for documento in documentos:
        if documento.titulo.lower() == alvo:
            return documento.caminho
    for documento in documentos:
        if documento.caminho.stem.lower() == alvo:
            return documento.caminho
    return None


def remover_arquivo(caminho: Path | None, *, backup: Path | None = None) -> bool:
    """Tira o `.md` da fonte: move para ``backup`` ou apaga.

    Projeto apagado nao deve continuar aparecendo no card, e quem some da pasta
    das fontes some do card na proxima sincronizacao. O conteudo nunca e'
    perdido em silencio: com ``backup`` o arquivo e' **movido** para la' (o
    ``.aya/trash`` do motor) e a pessoa pode recuperar; sem ``backup`` ele sai.
    Devolve ``False`` quando o arquivo ja' nao existia.
    """
    alvo = Path(caminho) if caminho is not None else None
    if alvo is None or not alvo.is_file():
        return False
    if backup is not None:
        backup.parent.mkdir(parents=True, exist_ok=True)
        # `replace` sobrescreve: dois deletes do mesmo nome nao viram erro.
        alvo.replace(backup)
        return True
    alvo.unlink()
    return True


def pasta_de_escrita(fontes: list[str], base: Path | None = None) -> Path | None:
    """Onde criar um arquivo novo: a primeira fonte que e pasta/utilizavel."""
    raiz = base or Path.cwd()
    for fonte in fontes:
        bruto = str(fonte or "").strip()
        if not bruto or any(chave in bruto for chave in "*?["):
            continue
        alvo = Path(bruto).expanduser()
        if not alvo.is_absolute():
            alvo = raiz / alvo
        if alvo.suffix.lower() == ".md":
            alvo = alvo.parent
        return alvo
    return None


def _slug(nome: str) -> str:
    """Nome de arquivo seguro a partir do projeto (``aya web`` -> ``aya-web``)."""
    limpo = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in nome.lower())
    return "-".join(parte for parte in limpo.split("-") if parte) or "backlog"


def criar_arquivo(
    pasta: Path, projeto: str, *, descricao: str = "", tipo: str = ""
) -> Path:
    """Cria ``<pasta>/<projeto>.md`` com o titulo (e a descricao, se houver)."""
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / f"{_slug(projeto)}.md"
    if not caminho.exists():
        partes = [f"# {projeto}", ""]
        if descricao.strip():
            partes += [descricao.strip(), ""]
        blob = "\n".join(partes).rstrip("\n") + "\n"
        caminho.write_text(blob, encoding="utf-8")
    return caminho


def _marcador_tamanho(tamanho: str) -> str:
    valor = " ".join(str(tamanho or "").split()).lower()
    return f"[{valor}]" if valor in _NIVEIS else ""


def append_item(
    caminho: Path,
    texto: str,
    *,
    projeto: str = "",
    tamanho: str = "",
    item_id: int = 0,
    descricao: str = "",
) -> None:
    """Acrescenta ``- [ ] texto [nivel] [id:N]`` no fim do arquivo.

    Nao reescreve o documento: comentario, secao e ordem de quem usa ficam
    intactos. Se o arquivo ainda nao existe, nasce com o titulo (e a descricao,
    quando o item foi criado junto com um projeto novo).
    """
    item = " ".join(str(texto or "").split())
    if not item:
        raise ValueError("item vazio")
    if not caminho.exists():
        caminho.parent.mkdir(parents=True, exist_ok=True)
        partes = [f"# {projeto or caminho.stem}", ""]
        if descricao.strip():
            partes += [descricao.strip(), ""]
        caminho.write_text("\n".join(partes), encoding="utf-8")
    atual = caminho.read_text(encoding="utf-8")
    marca = " ".join(
        parte
        for parte in (
            _marcador_tamanho(tamanho),
            f"<!-- aya:{item_id} -->" if item_id else "",
        )
        if parte
    )
    linha = f"- [ ] {item}{(' ' + marca) if marca else ''}"
    # Garante a quebra de linha da ultima linha antes de acrescentar a nova;
    # nada mais do arquivo e tocado (comentario e secao de quem usa ficam).
    if atual and not atual.endswith("\n"):
        atual = atual + "\n"
        caminho.write_text(atual, encoding="utf-8")
    with caminho.open("a", encoding="utf-8") as arquivo:
        arquivo.write(linha + "\n")


def gravar_id(caminho: Path, item_id: int, *, texto: str = "") -> bool:
    """Acrescenta ``[id:N]`` no fim da linha do item (sem tocar no resto).

    E o que liga a linha do `.md` a linha do banco: sem a marca, renomear o
    texto do item perderia o status/PR (o fingerprint muda). A escrita e
    cirurgica -- uma linha, o resto do documento fica intacto.
    """
    if not caminho.is_file() or not item_id:
        return False
    alvo = f"[id:{int(item_id)}]"
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    procurado = " ".join(str(texto or "").split()).lower()
    for indice, linha in enumerate(linhas):
        limpa = linha.strip()
        if not limpa.startswith(_ITEM_MARKS):
            continue
        if alvo in linha:
            return False
        corpo, _, _ = _marcadores(limpa[1:].strip())
        item, _ = normalize_item(corpo)
        if not procurado or item.lower() != procurado:
            continue
        linhas[indice] = f"{linha.rstrip()} {alvo}"
        caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
        return True
    return False


def gravar_tamanho(caminho: Path, item_id: int, tamanho: str, *, texto: str = "") -> bool:
    """Troca, acrescenta ou **tira** a tag de nivel (``[leve]``/``[alto]``).

    ``tamanho=""`` remove a tag: no vocabulario de hoje o vazio e' um valor
    ("o nivel do motor"), nao ausencia de edicao -- sem isso o item nunca
    voltaria ao raciocinio padrao pelo seletor da tela.
    """
    valor = " ".join(str(tamanho or "").split()).lower()
    if valor and valor not in _NIVEIS:
        return False
    if not caminho.is_file():
        return False
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    procurado = " ".join(str(texto or "").split()).lower()
    for indice, linha in enumerate(linhas):
        limpa = linha.strip()
        if not limpa.startswith(_ITEM_MARKS):
            continue
        corpo, _, _ = _marcadores(limpa[1:].strip())
        item, _ = normalize_item(corpo)
        # O id vem pelo comentario invisivel (o que a Aya escreve) ou pelo
        # `[id:N]` do arquivo antigo; os dois sao a mesma coisa.
        mesmo_id = bool(item_id) and _id_da_linha(linha) == int(item_id)
        if mesmo_id or (procurado and item.lower() == procurado):
            sem_tag = " ".join(_SIZE_RE.sub(" ", linha).split())
            linhas[indice] = f"{sem_tag} [{valor}]" if valor else sem_tag
            caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
            return True
    return False


def remover_item(caminho: Path, item_id: int, *, texto: str = "") -> bool:
    """Apaga a linha do item do documento (a fonte vence o banco).

    Achada pelo ``[id:N]``; sem a marca (item antigo), pelo texto exato. O
    resto do arquivo fica intacto -- comentario e secao continuam.
    """
    if not caminho.is_file():
        return False
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    alvo = int(item_id or 0)
    procurado = " ".join(str(texto or "").split()).lower()
    for indice, linha in enumerate(linhas):
        limpa = linha.strip()
        if not limpa.startswith(_ITEM_MARKS):
            continue
        if alvo and _id_da_linha(linha) == alvo:
            del linhas[indice]
            caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
            return True
        if not alvo and procurado:
            corpo, _, _ = _marcadores(limpa[1:].strip())
            item, _ = normalize_item(corpo)
            if item.lower() == procurado:
                del linhas[indice]
                caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
                return True
    return False


def gravar_descricao(caminho: Path, descricao: str) -> bool:
    """Grava (ou troca) o paragrafo de descricao antes da lista.

    A descricao e o que explica o projeto (e vira o contexto do prompt): vive
    no `.md`, entre o titulo `# ...` e a primeira lista. Sem lista ainda, ela
    entra logo abaixo do titulo. O resto do documento nao e tocado.
    """
    texto = str(descricao or "").strip()
    if not caminho.is_file() or not texto:
        return False
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    titulo = -1
    inicio = -1
    fim = -1
    for indice, linha in enumerate(linhas):
        limpa = linha.strip()
        if titulo < 0 and limpa.startswith("# "):
            titulo = indice
            continue
        if titulo < 0:
            continue
        if inicio < 0:
            if not limpa:
                continue
            if limpa.startswith(_ITEM_MARKS) or limpa.startswith("##"):
                break
            inicio = indice
            fim = indice
            continue
        if not limpa or limpa.startswith(("#", *_ITEM_MARKS)):
            break
        fim = indice
    novas = texto.splitlines()
    if inicio >= 0:
        linhas[inicio : fim + 1] = novas
    elif titulo >= 0:
        inserir = titulo + 1
        if inserir < len(linhas) and not linhas[inserir].strip():
            inserir += 1
        linhas[inserir:inserir] = [*novas, ""]
    else:
        linhas = [f"# {caminho.stem}", "", *novas, "", *linhas]
    caminho.write_text("\n".join(linhas).rstrip("\n") + "\n", encoding="utf-8")
    return True


def _id_da_linha(linha: str) -> int:
    """Id do banco na linha do item (``<!-- aya:12 -->`` ou ``[id:12]``).

    O arquivo aceita as duas formas; quem escreve usa o comentario invisivel
    (nao polui a leitura), e por isso comparar so' com ``[id:N]`` deixava de
    achar o item que a propria Aya criou.
    """
    achado = _ID_RE.search(linha)
    if achado is None:
        return 0
    return int(achado.group(1) or achado.group(2) or 0)


def marcar_concluido(caminho: Path, item_id: int, *, texto: str = "") -> bool:
    """Vira ``- [ ]`` em ``- [x]`` da linha do item (id ou texto). Cirurgico."""
    if not caminho.is_file():
        return False
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    alvo = int(item_id)
    for indice, linha in enumerate(linhas):
        limpa = linha.strip()
        if not limpa.startswith(_ITEM_MARKS):
            continue
        if alvo and _id_da_linha(linha) == alvo:
            linhas[indice] = _checar(linha)
            caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
            return True
    if texto:
        procurado = " ".join(texto.split()).lower()
        for indice, linha in enumerate(linhas):
            limpa = linha.strip()
            if not limpa.startswith(_ITEM_MARKS):
                continue
            corpo, _, _ = _marcadores(limpa[1:].strip())
            item, _ = normalize_item(corpo)
            if item.lower() == procurado:
                linhas[indice] = _checar(linha)
                caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
                return True
    return False


def gravar_titulo(caminho: Path, titulo: str) -> bool:
    """Troca a linha ``# titulo`` (o grupo de um projeto segue o titulo)."""
    if not caminho.is_file():
        return False
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    novo = " ".join(str(titulo or "").split())
    if not novo:
        return False
    for indice, linha in enumerate(linhas):
        if linha.lstrip().startswith("# "):
            linhas[indice] = f"# {novo}"
            caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
            return True
    linhas.insert(0, f"# {novo}")
    caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return True


def renomear_item(
    caminho: Path, item_id: int, texto: str, *, antigo: str = ""
) -> bool:
    """Troca o texto do item mantendo recuo, marcador, ``[x]``, tamanho e id.

    Cirurgico: so' o trecho do titulo muda. O ``[id:N]``/``<!-- aya:N -->`` e'
    reassentado no fim, porque o marcador de tamanho e o comentario moram nos
    extremos da linha e nao podem se perder na troca.
    """
    novo = " ".join(str(texto or "").split())
    if not caminho.is_file() or not novo:
        return False
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    alvo = int(item_id or 0)
    procurado = " ".join(str(antigo or "").split()).lower()
    for indice, linha in enumerate(linhas):
        limpa = linha.strip()
        if not limpa.startswith(_ITEM_MARKS) or _ID_RE.sub("", limpa) is None:
            continue
        achado = _id_da_linha(linha)
        corpo, _, _ = _marcadores(limpa[1:].strip())
        item, _ = normalize_item(corpo)
        if not ((alvo and achado == alvo) or (not alvo and procurado and item.lower() == procurado)):
            continue
        # Preserva: recuo, marcador (`-`/`*`), estado ([x]), tamanho e o id.
        # Recuo de lista aninhada: sai do corpo da LINHA (o `limpa` ja' perdeu).
        recuo = linha[: len(linha) - len(linha.lstrip())]
        marca = re.match(r"^([-*+])\s+", limpa)
        marcador = marca.group(1) if marca else "-"
        feito = bool(re.match(r"^[-*+]\s+\[x\]", limpa, re.IGNORECASE))
        tamanho = _SIZE_RE.search(linha)
        identificador = _ID_RE.search(linha)
        partes = [f"{recuo}{marcador} {'[x]' if feito else '[ ]'} {novo}"]
        if tamanho:
            partes.append(tamanho.group(0))
        if identificador:
            partes.append(identificador.group(0))
        linhas[indice] = " ".join(partes)
        caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
        return True
    return False


def _checar(linha: str) -> str:
    """``- [ ] x`` -> ``- [x] x`` preservando recuo e o resto da linha."""
    if re.match(r"^\s*[-*+]\s*\[x\]", linha, re.IGNORECASE):
        return linha
    trocado = re.sub(
        r"^(\s*[-*+]\s*)\[\s\]", r"\1[x]", linha, count=1, flags=re.IGNORECASE
    )
    if trocado != linha:
        return trocado
    # Linha sem checkbox (`- algo`): acrescenta o estado depois do marcador.
    casado = re.match(r"^(\s*[-*+]\s+)(.*)$", linha)
    if casado:
        return f"{casado.group(1)}[x] {casado.group(2)}"
    return linha


__all__ = [
    "Documento",
    "append_item",
    "arquivo_do_projeto",
    "criar_arquivo",
    "gravar_descricao",
    "gravar_id",
    "gravar_tamanho",
    "interpretar",
    "ler_fontes",
    "marcar_concluido",
    "pasta_de_escrita",
    "remover_item",
]
