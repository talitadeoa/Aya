"""Deteccao deterministica de intencoes (sem depender do LLM)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

REGISTER_RE = re.compile(
    r"^\s*(?:aya[,\s]+)?"
    r"(?:registre|registra|anote|anota|salve|salva|guarde|guarda|"
    r"crie\s+uma\s+nota(?:\s+sobre)?|cria\s+uma\s+nota(?:\s+sobre)?|nova\s+nota)"
    r"\b[:,]?\s*(.*)$",
    re.IGNORECASE | re.DOTALL,
)

PREFERENCE_RE = re.compile(
    r"^\s*(?:aya[,\s]+)?"
    r"(?:anote|anota|registre|registra|salve|salva|guarde|guarda)"
    r"\s+(?:isso\s+)?(?:a\s+|uma\s+)?(?:como\s+)?prefer[êe]ncia\s*[:,]?\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)

LEMBRAR_RE = re.compile(
    r"^\s*(?:aya[,\s]+)?lembre(?:-se)?\s+que\s+(.+)$",
    re.IGNORECASE | re.DOTALL,
)

TITLE_RE = re.compile(
    r"(?:chamad[ao]|titulad[ao]|t[íi]tulo|sobre)\s+[\"“']?(.+?)[\"”']?(?:[.;]|$)",
    re.IGNORECASE,
)

# Pistas fortes: sem elas, o pedido provavelmente nao precisa de memoria.
CONTEXT_STRONG = re.compile(
    r"\b(lembr\w*|mem[óo]ria|second\s*brain|decidim\w*|decis[ãa]o|"
    r"decis[õo]es|j[áa]\s+falamos|falamos\s+sobre|fal(?:ou|amos|ei)|"
    r"convers(?:ou|amos|ei)|hist[óo]rico|continue|retom\w*|retome)\b",
    re.IGNORECASE,
)

# Pistas fracas: so valem junto de um demonstrativo/possessivo ("aquele
# projeto", "do deploy", "minha nota"), evitando disparos como "nota fiscal".
CONTEXT_WEAK = re.compile(
    r"\b(projeto[s]?|nota[s]?|ideia[s]?|reuni[ãa]o|reuni[õo]es|"
    r"aprendi\w*|deploy|pesquisa)\b",
    re.IGNORECASE,
)
CONTEXT_DEICTIC = re.compile(
    r"\b(aquele|aquela|aquilo|esse|essa|isso|este|esta|nosso|nossa|"
    r"meu|minha|do|da|dos|das|sobre)\b",
    re.IGNORECASE,
)

DECISION_RE = re.compile(r"\b(decid\w*|decis\w+|escolhemos|vamos\s+usar|adotamos)\b", re.I)
MEETING_RE = re.compile(r"\b(reuni[ãa]o|meeting|call|sincroniza\w+)\b", re.I)
LEARNING_RE = re.compile(r"\b(aprendi|aprendizado|descobri|li\s+que)\b", re.I)
IDEA_RE = re.compile(r"\b(ideia|insight|pensamento)\b", re.I)


@dataclass
class RegisterIntent:
    kind: str
    content: str
    title: str = ""
    tags: list[str] = field(default_factory=list)
    folder: str | None = None


def classify_kind(text: str) -> str:
    if DECISION_RE.search(text):
        return "decision"
    if MEETING_RE.search(text):
        return "meeting"
    if LEARNING_RE.search(text):
        return "learning"
    if IDEA_RE.search(text):
        return "idea"
    return "note"


def derive_title(content: str, max_words: int = 9) -> str:
    clean = re.sub(r"\s+", " ", content).strip()
    if not clean:
        return "Nota sem titulo"
    first = re.split(r"(?<=[.!?])\s+", clean, maxsplit=1)[0]
    words = first.split()
    title = " ".join(words[:max_words]).strip(" .,:;!?-")
    return (title or "Nota sem titulo")[:80]


def parse_register(text: str) -> RegisterIntent | None:
    match = REGISTER_RE.match(text)
    if not match:
        return None
    raw_content = match.group(1).strip()
    kind = classify_kind(raw_content)
    content = re.sub(
        r"^(?:a\s+|uma\s+|o\s+)?"
        r"(?:nota|ideia|decis[ãa]o|reuni[ãa]o|aprendizado)"
        r"\s*(?:de\s+que\s+|que\s+|[:,]\s*)?",
        "",
        raw_content,
        count=1,
        flags=re.I,
    ).strip()
    content = re.sub(r"^(?:que|o seguinte|isso|isto)\s*[:,]?\s*", "", content, flags=re.I)
    title = ""
    title_match = TITLE_RE.search(content)
    if title_match:
        title = title_match.group(1).strip().strip("\"'“”")
    quoted = re.match(r"^[\"“'](.+?)[\"”']\s*[:\-]?\s*(.*)$", content, re.S)
    if quoted:
        title = title or quoted.group(1).strip()
        content = quoted.group(2).strip() or quoted.group(1).strip()
    tags = ["aya", kind]
    inline_tags = re.findall(r"(?<!\w)#([\w/\-]+)", content)
    tags.extend(inline_tags)
    content = re.sub(r"(?<!\w)#[\w/\-]+", "", content).strip()
    return RegisterIntent(
        kind=kind,
        content=content,
        title=title or derive_title(content),
        tags=_dedupe(tags),
    )


def parse_preference(text: str) -> str | None:
    """Detecta pedidos explicitos para aprender uma preferencia (taste)."""
    match = PREFERENCE_RE.match(text)
    if match:
        clean = re.sub(r"\s+", " ", match.group(1)).strip().lstrip("-* ").strip()
        return clean or None

    match = LEMBRAR_RE.match(text)
    if match:
        remainder = re.sub(r"\s+", " ", match.group(1)).strip()
        if re.search(
            r"\b(prefiro|gosto|não gosto|nao gosto|evite|não quero|nao quero)\b",
            remainder,
            re.IGNORECASE,
        ):
            remainder = re.sub(r"^eu\s+", "", remainder, flags=re.IGNORECASE)
            return remainder[0].upper() + remainder[1:]
    return None


def needs_second_brain_context(text: str) -> bool:
    """Busca memoria so quando ha pista de retomada/referencia ao passado."""
    if not text or not text.strip():
        return False
    if CONTEXT_STRONG.search(text):
        return True
    return bool(CONTEXT_WEAK.search(text) and CONTEXT_DEICTIC.search(text))


def format_context(
    hits,
    header: str = "## Contexto do Second Brain",
    max_chars: int = 480,
    max_total_chars: int = 1200,
    max_items: int = 3,
) -> str:
    """Monta um bloco curto: poucos trechos e com teto total de caracteres."""
    if not hits:
        return ""
    lines = [header, ""]
    total = 0
    for hit in hits[:max_items]:
        piece = hit.as_context(max_chars)
        if not piece:
            continue
        if total + len(piece) > max_total_chars:
            remaining = max_total_chars - total
            if remaining < 80:
                break
            piece = piece[:remaining].rstrip() + "..."
        lines.append(piece)
        total += len(piece)
    if len(lines) == 2:
        return ""
    return "\n".join(lines)


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        key = item.casefold()
        if key and key not in seen:
            seen.add(key)
            result.append(item)
    return result


# --------------------------------------------------------------- pendencias
#
# O pedido de mexer na colecao ("apaga a pendencia 12", "conclui a #7",
# "cria o projeto site") e' reconhecido por regra, **antes** do modelo. E' o
# mesmo caminho de `parse_reminder`: a acao e' destrutiva e pequena, entao
# pagar um turno de conversa (e esperar o provedor) para apagar uma linha e'
# desperdicio — e o pior sintoma, a tela demora a mudar.
#
# O que nao casa aqui continua indo para o agente: frases vagas ("limpa as
# pendencias") e pedidos com contexto ("apaga aquela do login") precisam de
# conversa. So' o pedido explicito, com verbo e alvo, atalha.

_PENDENCIA_WORD_RE = re.compile(
    r"\b(?:pend[êe]ncia|pend[êe]ncias|tarefa|tarefas|item|itens|backlog)\b",
    re.IGNORECASE,
)
_ID_RE = re.compile(
    r"#\s*(\d+)"
    r"|(?:n[úu]mero|id|item|tarefa|pend[êe]ncia)\s*#?\s*(\d+)"
    r"|(?:\ba|\bo)\s+(\d+)\b",
    re.IGNORECASE,
)
_TEXTO_RE = re.compile(
    r"(?:chamad[ao]|titulad[ao]|com\s+o\s+texto|que\s+diz)\s+[\"“']?(.+?)[\"”']?\s*$",
    re.IGNORECASE,
)

# Verbo de concluir que **so'** existe no vocabulario de tarefa: com um id e
# sem o substantivo da colecao, ainda da' para atalhar ("conclui a #9").
_DONE_FORTE_RE = re.compile(
    r"^\s*(?:aya[,\s]+)?(?:conclui|concluir|conclua|finaliza|finalizar|finalize|"
    r"fecha|fechar|feche|marca\s+como\s+(?:feito|conclu[íi]d[ao]))\b",
    re.IGNORECASE,
)
# Verbos ambiguos: "marca" e "termina" tambem valem para outra coisa ("marca
# uma reuniao"), entao so' atalham junto do substantivo da colecao.
_DONE_VERB_RE = re.compile(
    r"^\s*(?:aya[,\s]+)?(?:conclui|concluir|conclua|finaliza|finalizar|finalize|"
    r"fecha|fechar|feche|marca\s+como\s+(?:feito|conclu[íi]d[ao])|"
    r"marca|termina|terminar|termine)\b",
    re.IGNORECASE,
)
_REMOVE_VERB_RE = re.compile(
    r"^\s*(?:aya[,\s]+)?(?:apaga|apagar|apague|remove|remover|remova|deleta|"
    r"deletar|delete|exclui|excluir|exclua|tira|tirar|tire)\b",
    re.IGNORECASE,
)
# Editar: "muda o texto da 3 para X", "renomeia a tarefa 3 para X", "edita a 3
# para X". O verbo sozinho nao basta (checar abaixo), mas o par com `para X` e'
# o pedido completo.
_EDIT_VERB_RE = re.compile(
    r"^\s*(?:aya[,\s]+)?(?:muda|mudar|mude|move|mover|mova|altera|alterar|altere|"
    r"edita|editar|edite|renomeia|renomear|renomeie|troca|trocar|troque|atualiza|"
    r"atualizar|atualize)\b",
    re.IGNORECASE,
)
# "… para X" / "… por X" / "… como X": onde o texto novo comeca.
_NOVO_RE = re.compile(r"\b(?:para|pra|por|como)\s+(.+)$", re.IGNORECASE)

_ADD_VERB_RE = re.compile(
    r"^\s*(?:aya[,\s]+)?(?:adiciona|adicionar|adicione|acrescenta|acrescentar|"
    r"nova|novo|cria|criar|crie|anota|anotar|anote)\b",
    re.IGNORECASE,
)
_PROJECT_WORD_RE = re.compile(r"\bprojeto\b", re.IGNORECASE)
# Plural: "apaga **os projetos** aya e gaia das pendencias" e' um pedido de
# apagar varios, e nao de criar um projeto chamado "aya e gaia".
_PROJECT_WORD_PLURAL_RE = re.compile(r"\bprojetos\b", re.IGNORECASE)
_PROJECT_NAME_RE = re.compile(
    r"\bprojeto\s+(?:chamad[ao]\s+|de\s+|:)?"
    # Aspas fecham o nome (com espaco e tudo); sem aspas, para no fim da frase
    # ou antes do "para/pra" que abre a descricao.
    r"(?:[\"“']([^\"”'\n]+)[\"”']|([^\"”'\n]+?)(?=\s+(?:para|pra)\s+|\s*$))",
    re.IGNORECASE,
)
# Onde o nome do projeto termina e a descricao comeca ("site para vender").
_PROJECT_CUT_RE = re.compile(r"\s+(?:para|pra|que|com|por|onde)\b", re.IGNORECASE)
# Lista de nomes: "aya e gaia", "aya, gaia e blog" (vira uma acao por nome).
_PROJECT_LIST_SEP_RE = re.compile(r"\s*(?:,|\be\b|&)\s*", re.IGNORECASE)
# "das pendencias" / "do card" / "da lista": o lugar citado depois do alvo.
_COLLECTION_TAIL_RE = re.compile(
    r"\s+(?:d[aeo]s?\s+|n[ao]s?\s+|para\s+(?:as|os|a|o)\s+)?"
    r"(?:pend[êe]ncias|tarefas|itens|lista|card|aside|quadro)\b.*$",
    re.IGNORECASE,
)
# "cria o projeto X **e coloca a tarefa** Y": duas intencoes numa frase.
_CHAIN_RE = re.compile(
    r"\s+e\s+(?:coloca|coloque|poe|p[õo]e|adiciona|adicione|acrescenta|anota)\b",
    re.IGNORECASE,
)
# O projeto e' o **alvo** do verbo ("cria o projeto site") ou so' o **lugar**
# onde o item mora ("adiciona comprar cafe no projeto aya")? Só o primeiro caso
# mexe no projeto: sem esta checagem, "adiciona X no projeto aya" virava
# ``project_add`` e o item nunca era criado.
_PROJECT_HEAD_RE = re.compile(
    r"^\s*(?:aya[,\s]+)?"
    r"(?:apaga|apagar|apague|remove|remover|remova|deleta|deletar|delete|exclui|"
    r"excluir|exclua|tira|tirar|tire|cria|criar|crie|adiciona|adicionar|"
    r"adicione|nova|novo|acrescenta|acrescentar|anota|anotar|anote|renomeia|"
    r"renomear|renomeie|edita|editar|edite)\s+"
    r"(?:o\s+|a\s+|os\s+|as\s+|um\s+|uma\s+|meu\s+|minha\s+)?projetos?\b",
    re.IGNORECASE,
)


@dataclass
class PendingIntent:
    """Pedido explicito de mexer na colecao de pendencias.

    ``action`` e' a acao da ferramenta do motor (``add | done | remove | edit |
    move | project_add | project_remove``); os campos so' existem quando a acao
    usa. ``novo`` e' o texto/projeto de destino, separado do alvo (``id`` /
    ``texto`` / ``projeto``): "renomeia a tarefa 3 para **comprar pao**".
    """

    action: str
    id: int = 0
    texto: str = ""
    projeto: str = ""
    descricao: str = ""
    executor: str = ""
    repo: str = ""
    novo: str = ""
    # Escopo do alvo por texto (o projeto de **origem** em `move`; o projeto
    # que desambigua `done`/`remove`/`edit`).
    escopo: str = ""
    # Nomes de varios projetos numa acao so' ("apaga os projetos aya e gaia").
    projetos: list[str] = field(default_factory=list)


def _pendencia_alvo(text: str) -> tuple[int, str]:
    """(id, texto) citados na frase; ``(0, "")`` quando nao ha alvo explicito."""
    match = _ID_RE.search(text)
    if match:
        bruto = next((grupo for grupo in match.groups() if grupo), "")
        try:
            return int(bruto), ""
        except ValueError:
            return 0, ""
    texto_match = _TEXTO_RE.search(text)
    if texto_match:
        return 0, texto_match.group(1).strip(" .,;:-\"'“”")
    # Sem id e sem "chamada X": o alvo e' o que sobra depois do substantivo da
    # colecao ("exclui a tarefa comprar leite" -> "comprar leite").
    resto = _PENDENCIA_WORD_RE.split(text, maxsplit=1)
    if len(resto) == 2:
        sobra = re.sub(
            r"^\s*(?:(?:de|para|pra|do|da|no|na)\s+)?", "", resto[1].strip(), count=1
        )
        sobra = re.split(
            r"\b(?:no|na|do|da|para\s+o|para\s+a)\s+projeto\b", sobra, maxsplit=1
        )[0]
        sobra = sobra.strip(" .,;:-\"'“”")
        if sobra:
            return 0, sobra
    return 0, ""


def parse_pending_intent(text: str) -> PendingIntent | None:
    """Pedido explicito de mexer na colecao, ou ``None`` (vai para o modelo).

    Reconhece so' o que nao precisa de interpretacao:

    * ``apaga a pendencia 12`` / ``remove o item #7`` -> ``remove``;
    * ``conclui a tarefa 12`` / ``marca como feito a #7`` -> ``done``;
    * ``cria o projeto site`` / ``apaga o projeto blog`` -> ``project_*``;
    * ``adiciona a pendencia de comprar cafe`` -> ``add`` (o texto e' o resto).

    Frase sem o substantivo da colecao **e** sem id/projeto fica de fora: "apaga
    o arquivo X" e ``bash``/``write``, nao pendencia.

    Duas decisoes que vieram de pedidos reais que passavam raspando e viravam
    "nao tenho permissao" (o modelo caia em ``bash``/``write`` para editar o
    ``.md`` a mao):

    * **o verbo manda.** "adiciona ... no projeto aya" e ``add`` com destino,
      nunca ``project_add`` (o substantivo aparecia e a acao virava outra);
    * **a frase pode ter mais de um alvo.** "remove os projetos aya e gaia"
      carrega a lista em ``projetos``, e "cria o projeto doutorado e coloca a
      tarefa enviar prova" vira ``project_add`` **com** o item.
    """
    if not text or not text.strip():
        return None
    raw = _normalizar_espacos(text)
    # "... das pendencias" / "... no card" no fim e' o lugar onde a acao
    # acontece, nao parte do nome ou do texto do item. Sem tirar, o projeto
    # virava "aya das pendencias" e o item virava o pedido inteiro.
    raw = _COLLECTION_TAIL_RE.sub("", raw).strip()

    # A colecao foi citada antes de "projeto"? Entao o projeto e' o destino do
    # item ("adiciona a pendencia X no projeto site"), nao o alvo da acao.
    pendencia = _PENDENCIA_WORD_RE.search(raw)
    projeto = _PROJECT_WORD_RE.search(raw)
    plural = _PROJECT_WORD_PLURAL_RE.search(raw)
    falando_do_item = bool(pendencia and projeto and pendencia.start() < projeto.start())
    remover = bool(_REMOVE_VERB_RE.match(raw))
    criar = bool(_ADD_VERB_RE.match(raw))

    # "cria o projeto X e coloca a tarefa Y": duas intencoes numa frase. O
    # projeto nasce com o item dentro, senao a pessoa cria o projeto e o item
    # se perde (e o modelo inventa um `add` em projeto que ainda nao existe).
    cadeia = _intencao_de_projeto_e_item(raw, criar=criar, tem_projeto=bool(projeto))
    if cadeia is not None:
        return cadeia

    # Renomear/apagar/criar projeto: o alvo e' o nome, e o verbo decide o que
    # fazer. So' quando o verbo aponta para o **projeto** ("cria o projeto
    # site"); "adiciona X no projeto aya" e' `add`, checado mais abaixo.
    if (projeto or plural) and not falando_do_item and _PROJECT_HEAD_RE.match(raw):
        return _intencao_so_de_projeto(raw, plural=plural is not None, remover=remover, criar=criar)

    # Editar item: verbo de edicao + alvo + "para X". O destino e' o resto.
    if _EDIT_VERB_RE.match(raw):
        editado = _intencao_de_editar_item(raw)
        if editado is not None:
            return editado

    identificador, alvo_texto = _pendencia_alvo(raw)
    # Sem o substantivo da colecao, so' passa o verbo que nao tem outro
    # sentido nas tarefas E com um id explicito ("conclui a #9") — ou o `add`
    # que disse **onde** o item mora ("adiciona comprar cafe no projeto aya"):
    # o projeto citado ja' e' o contexto que faltava.
    if not pendencia:
        concluir_com_id = bool(identificador and _DONE_FORTE_RE.match(raw))
        item_com_projeto = bool(_ADD_VERB_RE.match(raw) and (projeto or plural))
        if not (concluir_com_id or item_com_projeto):
            return None
    # O projeto citado no fim desambigua o alvo por texto:
    # "remove a tarefa enviar prova **do projeto doutorado**".
    escopo = _projeto_do_pedido(raw)
    if _REMOVE_VERB_RE.match(raw) and (identificador or alvo_texto):
        return PendingIntent(
            action="remove", id=identificador, texto=alvo_texto, escopo=escopo
        )
    if _DONE_VERB_RE.match(raw) and (identificador or alvo_texto):
        return PendingIntent(
            action="done", id=identificador, texto=alvo_texto, escopo=escopo
        )
    if _ADD_VERB_RE.match(raw):
        return _intencao_de_adicionar(raw)
    return None


def _intencao_de_adicionar(raw: str) -> PendingIntent | None:
    """``add``: o texto do item e, se houver, o projeto de destino."""
    resto = _limpar_item(_ADD_VERB_RE.sub("", raw, count=1))
    projeto_item = _projeto_do_pedido(raw) or _projeto_no_inicio(raw)
    # "no projeto doutorado: enviar prova": os dois-pontos separam o nome do
    # item (a frase ditou primeiro o projeto e depois a tarefa).
    if ":" in projeto_item:
        nome_p, _, extra = projeto_item.partition(":")
        projeto_item = nome_p.strip()
        if extra.strip() and not resto:
            resto = _limpar_item(extra)
    if projeto_item:
        resto = _sem_projeto_no_texto(resto)
        resto = _sem_projeto_nome_no_texto(resto, projeto_item)
    if not resto:
        return None
    return PendingIntent(action="add", texto=resto, projeto=projeto_item)


def _intencao_de_projeto_e_item(
    raw: str, *, criar: bool, tem_projeto: bool
) -> PendingIntent | None:
    """"cria o projeto X e coloca a tarefa Y": projeto com item dentro.

    O projeto nasce com o item junto, senao a pessoa cria o projeto e o item se
    perde (e o modelo inventa um `add` em projeto que ainda nao existe).
    """
    cadeia = _CHAIN_RE.search(raw)
    if not (cadeia and criar and tem_projeto):
        return None
    cabeca = raw[: cadeia.start()]
    cauda = raw[cadeia.end() :]
    nome_c = _nome_do_projeto(cabeca)
    item_c = _limpar_item(_ADD_VERB_RE.sub("", "adiciona " + cauda, count=1))
    if not (nome_c and item_c):
        return None
    return PendingIntent(
        action="project_add",
        projeto=nome_c,
        texto=item_c,
        descricao=_descricao_do_projeto(cabeca, nome_c),
    )


def _intencao_so_de_projeto(
    raw: str, *, plural: bool, remover: bool, criar: bool
) -> PendingIntent | None:
    """Renomear/apagar/criar **projeto**: o alvo e' o nome, o verbo decide.

    So' quando o verbo aponta para o projeto ("cria o projeto site");
    "adiciona X no projeto aya" e' `add` e nao passa por aqui.
    """
    nomes = _nomes_dos_projetos(raw, plural=plural)
    nome = nomes[0] if nomes else ""
    if not nome:
        return None
    # "renomeia o projeto site para blog": edicao, nao criacao.
    if _EDIT_VERB_RE.match(raw):
        novo_match = _NOVO_RE.search(raw)
        if novo_match:
            novo = novo_match.group(1).strip(" ,.;:-\"'“”")
            if novo and novo.lower() != nome.lower():
                return PendingIntent(action="project_edit", projeto=nome, novo=novo)
    if remover:
        if len(nomes) > 1:
            return PendingIntent(action="project_remove", projeto=nome, projetos=nomes)
        return PendingIntent(action="project_remove", projeto=nome)
    if criar:
        return PendingIntent(
            action="project_add",
            projeto=nome,
            descricao=_descricao_do_projeto(raw, nome),
        )
    return None


def _intencao_de_editar_item(raw: str) -> PendingIntent | None:
    """Editar item: verbo de edicao + alvo + "para X" (texto ou projeto).

    "... para o projeto blog" muda o **projeto** (``move``); o resto muda o
    **texto** (``edit``). O projeto citado antes do "para" e' a origem quando o
    verbo e' "mover".
    """
    novo_match = _NOVO_RE.search(raw)
    if not novo_match:
        return None
    # O alvo e' o que ficou entre o verbo e o "para X".
    cabeca = raw[: novo_match.start()]
    id_alvo, texto_alvo = _pendencia_alvo(cabeca)
    novo = novo_match.group(1).strip(" ,.;:-\"'“”")
    projeto_destino = _projeto_do_pedido(novo) or _projeto_apos_para(novo)
    if projeto_destino:
        origem = ""
        if re.match(r"^\s*(?:aya[,\s]+)?(?:move|mover|mova)\b", raw, re.I):
            origem = _projeto_no_inicio(cabeca)
            if origem:
                texto_alvo = _sem_projeto_no_texto(texto_alvo)
        return PendingIntent(
            action="move",
            id=id_alvo,
            texto=texto_alvo,
            projeto=projeto_destino,
            escopo=origem,
        )
    # "... de <texto> para ...": o alvo vem depois do "de"/"da".
    if not id_alvo and not texto_alvo:
        achado = re.search(r"\b(?:de|da|do)\s+[\"“']?(.+?)[\"“']?\s*$", cabeca, re.IGNORECASE)
        if achado:
            texto_alvo = achado.group(1).strip(" ,.;:-\"'“”")
    if (id_alvo or texto_alvo) and novo:
        return PendingIntent(action="edit", id=id_alvo, texto=texto_alvo, novo=novo)
    return None


def _normalizar_espacos(texto: str) -> str:
    return " ".join(str(texto or "").split()).strip()


def _limpar_item(texto: str) -> str:
    """Tira o substantivo da colecao e a pontuacao do texto do item.

    "adiciona a pendencia de comprar cafe" -> "comprar cafe"; sem isso o
    titulo nasceria com a palavra "pendencia" dentro.
    """
    limpo = re.sub(
        r"^(?:a\s+|uma\s+|o\s+|de\s+)?(?:pend[êe]ncia|tarefa|item|backlog)"
        r"\s*(?:(?:de|para|pra|no|na)\s+|[:,]\s*)?",
        "",
        _normalizar_espacos(texto),
        count=1,
        flags=re.IGNORECASE,
    )
    return limpo.strip(" ,.;:-\"'“”").strip()


def _nome_do_projeto(texto: str) -> str:
    """O nome que vem depois de "projeto" (respeitando aspas e descricao)."""
    achado = _PROJECT_NAME_RE.search(texto)
    bruto = ""
    if achado:
        bruto = (achado.group(1) or achado.group(2) or "").strip(" ,.;:-")
    return _PROJECT_CUT_RE.split(bruto, maxsplit=1)[0].strip(" ,.;:-")


def _nomes_dos_projetos(texto: str, *, plural: bool = False) -> list[str]:
    """Todos os nomes citados na frase, na ordem ("aya e gaia" -> dois).

    So' divide quando a pessoa falou no plural ("os projetos") ou usou virgula:
    "cria o projeto aya e gaia" seria um projeto so' com o nome composto, e
    chutar a divisao criaria dois projetos que ninguem pediu.
    """
    achado = re.search(r"\bprojetos?\b\s*(?:chamad[ao]s?\s+|de\s+|:\s*)?(.*)$", texto, re.I)
    if not achado:
        return []
    resto = _COLLECTION_TAIL_RE.sub("", achado.group(1)).strip(" ,.;:-")
    if not resto:
        return []
    if not plural:
        nome = _PROJECT_CUT_RE.split(resto, maxsplit=1)[0].strip(" ,.;:-\"'“”")
        return [nome] if nome else []
    partes = [
        _PROJECT_CUT_RE.split(parte, maxsplit=1)[0].strip(" ,.;:-\"'“”")
        for parte in _PROJECT_LIST_SEP_RE.split(resto)
    ]
    nomes = [parte for parte in partes if parte]
    # Cada nome ainda pode carregar "o projeto X" ("aya e o projeto gaia").
    limpos = [re.sub(r"^(?:o\s+|a\s+)?projetos?\s+", "", n).strip() for n in nomes]
    return [n for n in limpos if n]


def _projeto_no_inicio(texto: str) -> str:
    """``"do projeto doutorado"`` / ``"no projeto aya"`` -> nome."""
    achado = re.search(
        r"\b(?:no|na|do|da|em|para\s+o|para\s+a)\s+projeto\s+[\"“']?([^\"”'\n,]+?)[\"“']?\s*$",
        texto,
        re.IGNORECASE,
    )
    return achado.group(1).strip(" ,.;:-") if achado else ""


def _sem_projeto_nome_no_texto(texto: str, nome: str) -> str:
    """Tira o nome do projeto que ficou colado no texto do item.

    "adiciona **no projeto doutorado:** enviar prova" -> "enviar prova". O
    marcador pode vir no meio da frase e trazer dois-pontos depois; sem tirar,
    o projeto viraria parte do titulo da tarefa.
    """
    if not nome:
        return texto
    limpo = re.sub(
        r"\s*(?:(?:no|na|n[oa]s?|do|da|d[oa]s?|em|para\s+[oa]s?)\s+)?"
        r"projeto\s+" + re.escape(nome),
        "",
        texto,
        flags=re.IGNORECASE,
    )
    return limpo.strip(" ,.;:-\"'“”")


def _projeto_apos_para(texto: str) -> str:
    """``"o projeto blog"`` / ``"projeto blog"`` -> ``"blog"`` (destino do move)."""
    match = re.search(
        r"^\s*(?:o\s+|a\s+)?projeto\s+[\"“']?([^\"”'\n]+?)[\"”']?\s*$",
        texto,
        re.IGNORECASE,
    )
    return match.group(1).strip(" ,.;:-") if match else ""


def _sem_projeto_no_texto(texto: str) -> str:
    """Tira o ``"no projeto site"`` do fim do texto do item (ele ja' e' campo)."""
    return re.split(
        r"\s+(?:no|na|do|da|para\s+o|para\s+a)\s+projeto\b",
        texto,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0].strip(" ,.;:-")


def _projeto_do_pedido(text: str) -> str:
    """``"no projeto site"`` -> ``"site"`` (o projeto citado no pedido)."""
    match = re.search(
        r"\b(?:no|na|do|da|para\s+o|para\s+a)\s+projeto\s+[\"“']?([^\"”'\n,]+?)[\"”']?\s*$",
        text,
        re.IGNORECASE,
    )
    return match.group(1).strip(" ,.;:-") if match else ""


def _descricao_do_projeto(text: str, nome: str) -> str:
    """``"cria o projeto site para vender cursos"`` -> ``"vender cursos"``.

    O pedido ja' disse o nome; guardar "site para vender cursos" como nome
    criaria um projeto cujo titulo contradiz o pedido.
    """
    resto = text.split(nome, 1)[-1].strip(" ,.;:-\"'“”")
    resto = re.sub(
        r"^(?:para|pra|que|com|por|onde|de)(?:\s+(?:o|a|os|as))?\s+",
        "",
        resto,
        flags=re.IGNORECASE,
    )
    return resto if 3 < len(resto) < 200 else ""
