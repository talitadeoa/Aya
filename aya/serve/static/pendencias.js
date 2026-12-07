/**
 * Tela e card das pendencias — do NUCLEO, nao do perfil.
 *
 * O backend sempre foi do motor (`aya/pendencias/`, rotas `/pendencias/*`,
 * tabela `pending_items`): projetos e tarefas todo mundo tem. A tela tinha
 * ficado no perfil (`aya_personal/web/backlog.js`), entao uma instalacao sem
 * perfil criava item pelo chat e nao via nada mudar. Agora o `.js` mora em
 * `aya/serve/static/` (allowlist em `aya/serve/web.py`) e o `index.html` o
 * importa uma vez, como qualquer asset do nucleo.
 *
 * Contrato com o `index.html` (`carregarPendencias`):
 *
 * * ``estilo``    — CSS da tela, injetado uma vez no boot;
 * * ``montar()``  — chamado uma vez, depois do parse do `index.html`: adota as
 *                   funcoes do chat (`window.Aya` + as do proprio `index.html`)
 *                   e liga os botoes do header da tela;
 * * ``render()``  — a tela abriu (`#pendencias`): carrega do motor e desenha;
 * * ``card()``    — recarrega o card do aside (boot, login, fim de turno);
 * * ``evento``    — mapa tipo do SSE -> tratamento (`backlog` redesenha).
 *
 * Sem ``botao``: o header nao ganha pill (a linha do topo estava cheia). Quem
 * navega e o card do aside, que abre a tela `#pendencias` pelo hash, ou a barra
 * de telas no celular.
 */

/** Funcoes do chat. Preenchidas por `montar()` (uma vez). */
let $ = () => null;
let porId = () => null;
let el = () => null;
let texto = (valor) => String(valor == null ? "" : valor);
let api = async () => ({});
let aviso = () => {};
let tratar401 = () => {};
let irParaTela = () => {};
let voltarAoChat = () => {};
let cartao = (opcoes) => null;
// Rotulo da colecao, do motor (`GET /pendencias`). O perfil pode trocar por
// `Capability.pending_label`; sem perfil, o padrao do nucleo continua "Pendências".
let rotulo = "Pendências";

/** Estado da tela (modulo-level: a tela e a unica dona dele). */
const estado = {
  // Aberto por padrao: o card do aside ja nasce mostrando os projetos.
  abertura: { card: true },
  dados: null,
  erro: "",
  grupos: {},
  // Recarga em voo: N eventos `backlog` no mesmo turno viram uma requisicao
  // so (a tela recarrega de forma idempotente).
  recarga: null,
  rascunho: {
    card: { texto: "", projeto: "", tamanho: "" },
    tela: { texto: "", projeto: "", tamanho: "" },
  },
  // Projeto novo/editado (nome, tipo, executor, repo, pasta, descricao).
  projeto: {
    nome: "", tipo: "codigo", executor: "", repo: "", pasta: "", descricao: "",
  },
  projetoAberto: false,
  detect: "",
};

/** Tipos de projeto: o que ele e. O executor sugerido vem do motor. */
const TIPOS = {
  codigo: "código (repo + PR)",
  automacao: "automação (script/pasta)",
  conteudo: "conteúdo (vídeo, animação, texto)",
  manual: "manual (só a lista)",
};

/** Executores: o que o worker faz quando o item é despachado. */
const EXECUTORES = {
  pr: "abre PR no GitHub",
  pasta: "o pi trabalha na pasta e entrega um arquivo",
  manual: "não roda nada: eu fecho o item",
};

/** Nivel de raciocinio do item: vai como `--thinking` para o pi.
 *
 * Sao os MESMOS valores de `agent.thinking` (`aya/config/models.py::
 * THINKING_LEVELS`) e do seletor "raciocinio" do card do motor no web — nao ha
 * vocabulario novo para aprender. `""` = o nivel do motor (o `[pi] extra_args`
 * de quem configurou), e nao "sem raciocinio".
 */
const NIVEIS = {
  "": "nível do motor",
  off: "sem raciocínio",
  leve: "leve",
  medio: "médio",
  alto: "alto",
};

const STATUS = {
  pending: ["pendente", "", "pend"],
  queued: ["enviado ao pi", "warn", "pi"],
  running: ["em execução no pi", "warn", "pi"],
  pr: ["PR aberto", "ok", "PR"],
  done: ["concluído", "ok", "feito"],
  failed: ["erro", "err", "erro"],
};

/* ------------------------------------------------------------- leitura --- */
/** Estado do card e da tela, ou null quando o motor nao expoe as pendencias. */
async function carregar() {
  if (estado.recarga) return estado.recarga;
  const promessa = ler();
  estado.recarga = promessa;
  try {
    return await promessa;
  } finally {
    estado.recarga = null;
  }
}

/** A leitura de verdade (uma por vez, ver `carregar`). */
async function ler() {
  const slot = porId("pendencias-card");
  // Sem `GET /pendencias` (503) ou com falha, as duas peles somem: melhor
  // nada do que um card mentindo "vazio".
  const esconder = (motivo) => {
    estado.erro = motivo;
    if (slot.hidden !== undefined) {
      slot.hidden = true;
      slot.replaceChildren();
    }
    pintarTela(null);
  };
  try {
    const dados = pintar(await api("/pendencias"));
    return dados;
  } catch (erro) {
    if (erro.status === 401) { tratar401(erro); return null; }
    esconder(texto(erro.message) || "pendências indisponíveis neste motor");
    return null;
  }
}

/** Botao "atualizar": le os `.md` das fontes configuradas (offline). */
async function sincronizar(botao) {
  const rotuloOriginal = botao.textContent;
  botao.disabled = true;
  botao.textContent = "consultando…";
  try {
    const resultado = await api("/pendencias/sync", { method: "POST", body: "{}" });
    const partes = [
      (resultado.pages || 0) + " arquivo(s)",
      (resultado.inserted || 0) + " novo(s)",
      (resultado.updated || 0) + " atualizado(s)",
    ];
    if (resultado.removed) partes.push((resultado.removed) + " removido(s)");
    if (resultado.moved) partes.push((resultado.moved) + " grupo(s) renomeado(s)");
    if (resultado.purged) partes.push((resultado.purged) + " projeto(s) sem arquivo removido(s)");
    aviso("success", "pendências: " + partes.join(", ") + ".");
    await carregar();
  } catch (erro) {
    if (erro.status === 401) { tratar401(erro); return; }
    const motivo = erro.status === 503
      ? "pendências desligadas no motor (pendencias.enabled = false)."
      : texto(erro.message);
    aviso("error", "não consegui atualizar as pendências: " + motivo);
  } finally {
    botao.disabled = false;
    botao.textContent = rotuloOriginal;
  }
}

/** "Executar": enfileira o item no pi (o pi implementa e abre o PR). */
async function executar(item, botao) {
  const ok = window.confirm(
    "Enviar este item ao pi agora?\n\n" + texto(item.title)
    + "\n\nO pi implementa no repositório e abre um PR.",
  );
  if (!ok) return;
  const rotuloOriginal = botao.textContent;
  botao.disabled = true;
  botao.textContent = "enviando…";
  try {
    const dados = await api("/pendencias/run", {
      method: "POST",
      body: JSON.stringify({ id: item.id }),
    });
    aviso("success", "item #" + texto((dados.item || {}).id || item.id)
      + " enviado ao pi: " + texto((dados.item || {}).status_label || "na fila"));
    await carregar();
  } catch (erro) {
    if (erro.status === 401) { tratar401(erro); return; }
    const motivo = erro.status === 409
      ? "o motor está num turno; tente quando terminar"
      : texto(erro.message);
    aviso("error", "não consegui enviar o item: " + motivo);
  } finally {
    botao.disabled = false;
    botao.textContent = rotuloOriginal;
  }
}

/* --------------------------------------------------------------- desenho --- */
/** Item pronto para a tela (rotulo e classe de status). */
function itemStatus(item) {
  const chave = texto(item.status);
  const [rotuloStatus, classe] = STATUS[chave] || [texto(item.status_label) || chave, ""];
  return { chave, rotulo: rotuloStatus, classe };
}

function tag(item) {
  const { rotulo: rotuloStatus, classe } = itemStatus(item);
  return el("span", { class: "tag " + classe }, rotuloStatus);
}

/** Constroi o botao/acao principal de um item. */
function acaoPrincipal(item, { executavel, concluivel }) {
  if (concluivel) {
    return el("button", {
      class: "pill acao-principal",
      type: "button",
      title: "marcar como feito (o .md ganha `- [x]`)",
      onclick: (evento) => concluir(item, evento.currentTarget),
    }, "concluir");
  }
  if (executavel) {
    return el("button", {
      class: "pill acao-principal",
      type: "button",
      title: "enviar este item ao pi (o executor do projeto decide o quê)",
      onclick: (evento) => executar(item, evento.currentTarget),
    }, "executar");
  }
  return null;
}

/** Constroi as acoes secundarias (copiar, nivel de raciocinio). */
function acoesSecundarias(item, local) {
  const artefato = texto(item.artifact);
  const seletorNivel = el("select", {
    class: "nivel-sel",
    title: "nível de raciocínio deste item (vai como --thinking para o pi)",
    onchange: (evento) => marcarNivel(item, evento.target.value),
  }, Object.entries(NIVEIS).map(([valor, rotuloNivel]) =>
    el("option", {
      value: valor,
      ...(texto(item.size) === valor ? { selected: "selected" } : {}),
    }, rotuloNivel)));

  const copiar = artefato
    ? el("button", {
        class: "pill icone",
        type: "button",
        title: "copiar o caminho do entregável: " + artefato,
        onclick: () => copiarCaminho(artefato),
      }, "⎘")
    : null;

  // Na tela grande, mostra as ações lado a lado; no card, agrupa num menu.
  if (local === "card") {
    const opcoes = [];
    if (copiar) opcoes.push(el("option", { value: "copiar" }, "copiar caminho"));
    opcoes.push(el("option", { value: "" },
      "raciocínio: " + (NIVEIS[item.size] || item.size || "—")));
    Object.entries(NIVEIS).forEach(([valor, rotuloNivel]) => {
      opcoes.push(el("option", { value: "nivel:" + valor }, "  → " + rotuloNivel));
    });

    const menu = el("select", {
      class: "pill menu-acoes",
      title: "mais ações",
      onchange: (evento) => {
        const valor = evento.target.value;
        evento.target.value = "";
        if (valor === "copiar") copiarCaminho(artefato);
        if (valor.startsWith("nivel:")) marcarNivel(item, valor.split(":")[1]);
      },
    }, el("option", { value: "" }, "···"), ...opcoes);
    return [menu];
  }

  return [copiar, seletorNivel].filter(Boolean);
}

/** Linha de um item: cabecalho + meta + acoes.
 *
 * No card (estreito) a meta fica escondida e as acoes secundarias viram um
 * menu "···". Na tela, tudo aparece em blocos separados para ler sem pressa.
 */
function linha(item, local) {
  const { chave } = itemStatus(item);
  const ocupado = chave === "queued" || chave === "running";
  const manual = texto(item.executor) === "manual";
  const executavel = !manual && (chave === "pending" || chave === "failed");
  const concluivel = manual && (chave === "pending" || chave === "failed");
  const nivel = texto(item.size) ? NIVEIS[item.size] || item.size : "";
  const artefato = texto(item.artifact);
  const detalhe = artefato
    ? artefato
    : item.repo && chave === "running" ? item.branch || "" : "";
  const pr = item.pr_url
    ? el("a", {
        class: "pr",
        href: texto(item.pr_url),
        target: "_blank",
        rel: "noopener noreferrer",
        title: "abrir o pull request",
      }, "#" + (item.pr_number || "PR"))
    : null;
  const erro = item.status === "failed" && item.error
    ? el("span", { class: "erro", title: texto(item.error) }, texto(item.error))
    : null;

  const cabecalho = el("div", { class: "item-cabecalho" },
    el("span", { class: "texto", title: texto(item.title) }, texto(item.title)),
    local === "card" ? tag(item) : null,
  );

  const temMeta = nivel || detalhe || pr || erro;
  const meta = local !== "card" && temMeta
    ? el("div", { class: "item-meta" },
        nivel ? el("span", { class: "nivel" }, nivel) : null,
        detalhe ? el("small", { title: detalhe }, detalhe) : null,
        pr,
        erro,
      )
    : null;

  const principal = acaoPrincipal(item, { executavel, concluivel });
  const acoes = el("div", { class: "item-acoes" },
    local !== "card" ? tag(item) : null,
    principal,
    ...(local !== "card" ? acoesSecundarias(item, local) : []),
    ocupado && local !== "card" ? el("span", { class: "dica" }, "aguarde") : null,
    local === "card" ? acoesSecundarias(item, local) : null,
  );

  return el("li", { "data-id": texto(item.id) },
    cabecalho,
    meta,
    acoes,
  );
}

/** Copia o caminho do entregável (a pasta pode estar noutra máquina). */
async function copiarCaminho(caminho) {
  try {
    await navigator.clipboard.writeText(caminho);
    aviso("success", "caminho copiado: " + caminho);
  } catch {
    aviso("info", caminho);
  }
}

/** Nivel de raciocinio do item: grava no motor (`/pendencias/item`) e no `.md`. */
async function marcarNivel(item, valor) {
  try {
    await api("/pendencias/item", {
      method: "POST",
      body: JSON.stringify({ id: item.id, size: valor }),
    });
    await carregar();
  } catch (erro) {
    if (erro.status === 401) return tratar401(erro);
    aviso("error", "não consegui mudar o raciocínio: " + texto(erro.message));
  }
}

/** "Apagar projeto": itens, `.md` (para o lixo do motor) e registro no TOML. */
async function apagarProjeto(nome, botao) {
  const ok = window.confirm(
    'Apagar o projeto "' + nome + '"?\n\n'
    + "Os itens saem da lista e o .md vai para a lixeira do motor. "
    + "Não dá para desfazer pela tela.",
  );
  if (!ok) return;
  const rotuloOriginal = botao.textContent;
  botao.disabled = true;
  botao.textContent = "apagando…";
  try {
    const resultado = await api("/pendencias/project/remove", {
      method: "POST",
      body: JSON.stringify({ project: nome }),
    });
    const itens = (resultado && resultado.items) || 0;
    aviso("success", "projeto " + nome + " apagado"
      + (itens ? " (" + itens + " item(ns))" : "") + ".");
    await carregar();
  } catch (erro) {
    if (erro.status === 401) return tratar401(erro);
    aviso("error", "não consegui apagar o projeto: " + texto(erro.message));
    botao.disabled = false;
    botao.textContent = rotuloOriginal;
  }
}

/** "Concluir": fecha o item manual (banco + `- [x]` no `.md`). */
async function concluir(item, botao) {
  const rotuloOriginal = botao.textContent;
  botao.disabled = true;
  botao.textContent = "fechando…";
  try {
    await api("/pendencias/done", {
      method: "POST",
      body: JSON.stringify({ id: item.id }),
    });
    aviso("success", "item concluído: " + texto(item.title));
    await carregar();
  } catch (erro) {
    if (erro.status === 401) return tratar401(erro);
    aviso("error", "não consegui concluir: " + texto(erro.message));
  } finally {
    botao.disabled = false;
    botao.textContent = rotuloOriginal;
  }
}

/** Collapsible de um projeto (arquivo .md ou itens avulsos do chat).
 *
 * O aberto/fechado vem do servidor (`grupo.open`: projeto com pendencia) mas
 * a pessoa manda: o que ela clicou fica em `estado.grupos`, para o redesenho
 * do SSE nao fechar o que ela abriu.
 */
function grupoDoProjeto(grupo, { local }) {
  const itens = Array.isArray(grupo.items) ? grupo.items : [];
  const chaveGrupo = texto(grupo.project || grupo.page_id || "chat");
  const chaveEstado = local + ":" + chaveGrupo;
  const contagens = Object.entries(grupo.counts || {})
    .filter(([chave, total]) => total > 0 && chave !== "done")
    // O aside e estreito: so o que pede acao. A tela tem espaco para o rotulo
    // inteiro de cada estado.
    .filter(([chave]) => local !== "card" || chave === "pending" || chave === "failed")
    .map(([chave, total]) => {
      const [rotuloStatus, classe, curto] = STATUS[chave] || [chave, "", chave];
      return el("span", { class: classe === "err" ? "erro-contagem" : "",
                          title: rotuloStatus + ": " + total },
        (local === "card" ? curto : rotuloStatus) + " " + total);
    });
  const aberto = chaveEstado in estado.grupos
    ? estado.grupos[chaveEstado]
    : Boolean(grupo.open);
  const executor = texto(grupo.executor);
  const alvo = texto(grupo.repo) || texto(grupo.pasta);
  // O cabecalho diz ONDE o projeto mora e COMO o item e entregue: e o que a
  // pessoa precisa para saber se "executar" vai abrir PR ou só um arquivo.
  const destino = grupo.needs_setup
    ? " · falta configurar: clique para abrir o projeto"
    : (alvo ? " · " + alvo : "")
      + (executor ? " · " + (EXECUTORES[executor] || executor) : "");
  // `data-projeto` e' o gancho do realce do nucleo (`pintarMudancas` no
  // `index.html`): o evento `backlog` com `project` pulsa o grupo inteiro.
  const no = el("details", {
    class: "projeto",
    "data-projeto": chaveGrupo,
    ...(aberto ? { open: "" } : {}),
  },
    el("summary", { title: chaveGrupo + destino },
      el("span", { class: "titulo" }, grupo.title || grupo.project || "projeto"),
      grupo.needs_repo
        ? el("span", { class: "repo falta" }, "sem repositório")
        : grupo.needs_pasta
          ? el("span", { class: "repo falta" }, "sem pasta")
          : el("span", { class: "repo" }, alvo),
      executor ? el("span", { class: "executor" }, executor) : null,
      el("span", { class: "contagem dica" }, contagens)),
    grupo.descricao
      ? el("p", { class: "descricao" }, texto(grupo.descricao))
      : null,
    itens.length
      ? el("ul", {}, itens.map((item) => linha(item, local)))
      : el("p", { class: "vazio" }, "nenhum item neste projeto"),
  );
  // Apagar o projeto: so' onde ele existe de verdade (arquivo ou registro).
  // O grupo `chat` sao itens avulsos e nao tem projeto para apagar.
  if (local === "tela" && chaveGrupo && chaveGrupo !== "chat") {
    const apagar = el("button", {
      class: "pill perigo apagar-projeto",
      type: "button",
      title: "apagar este projeto (os itens saem e o .md vai para o lixo do motor)",
      onclick: (evento) => apagarProjeto(chaveGrupo, evento.currentTarget),
    }, "apagar projeto");
    no.querySelector("summary").append(apagar);
  }
  no.addEventListener("toggle", () => {
    estado.grupos[chaveEstado] = no.open;
  });
  return no;
}

/** Resumo curto do cabecalho: sem repetir "item(ns) · pendente(s)". */
function resumo(dados, grupos) {
  const total = (dados.counts && dados.counts.total) || 0;
  const pendentes = (dados.counts && dados.counts.pending) || 0;
  const worker = dados.worker || {};
  const partes = [];
  if (total) partes.push(total + (total === 1 ? " item" : " itens"));
  if (pendentes) partes.push(pendentes + (pendentes === 1 ? " pendente" : " pendentes"));
  if (!partes.length) partes.push(grupos.length ? "nada pendente" : "vazio");
  if (worker.processing) partes.push("executando #" + worker.processing);
  return partes.join(" · ");
}

/**
 * Resumo CURTO para o card do aside, no mesmo formato dos outros cards
 * ("0/7 ligadas"): na coluna de 291px o cabecalho ja tem seta, titulo e
 * "atualizar", e a frase completa empurrava o titulo para "Pac...". O texto
 * completo continua no `title` e na tela `#pendencias`.
 */
function resumoCurto(dados) {
  const total = (dados.counts && dados.counts.total) || 0;
  const pendentes = (dados.counts && dados.counts.pending) || 0;
  return pendentes + "/" + total + " pendentes";
}

/** Id do campo com o foco (se houver), para o redesenho do SSE nao roubar o
 *  cursor de quem esta escrevendo um item novo. */
function foco() {
  const ativo = document.activeElement;
  if (!(ativo instanceof HTMLElement) || !ativo.id) return "";
  return ativo.closest("#pendencias-card, #pendencias-tela") ? ativo.id : "";
}

/** Redesenha card e tela a partir do JSON de `GET /pendencias`. */
function pintar(dados) {
  const campoComFoco = foco();
  estado.dados = dados || null;
  // O rotulo da colecao vem do motor (`label`), que o perfil publica em
  // `Capability.pending_label`. Sem ele, o padrao do nucleo continua valendo:
  // trocar o vocabulario nunca quebra a tela (os ids/classes sao proprios).
  if (dados && typeof dados.label === "string" && dados.label.trim()) {
    rotulo = dados.label.trim();
  }
  pintarCard();
  pintarTela(estado.dados);
  if (campoComFoco) $(`#${campoComFoco}`)?.focus();
  // O realce do nucleo (`.mudou`) tem de rodar DEPOIS do redesenho: os `<li>`
  // de agora sao elementos novos, e pintar antes seria pintar os descartados.
  // O `index.html` expoe a funcao em `window.Aya`; sem ela nao ha o que
  // realcar e o redesenho continua valendo.
  try {
    window.Aya?.pintarMudancas?.();
  } catch (erro) {
    console.warn("realce das pendências falhou:", erro);
  }
  return dados;
}

/** Redesenha SO o card do aside. */
function pintarCard() {
  const alvo = porId("pendencias-card");
  const dados = estado.dados;
  if (!dados || !dados.enabled) {
    alvo.hidden = true;
    alvo.replaceChildren();
    return;
  }
  alvo.hidden = false;
  alvo.replaceChildren(cardDoAside(dados));
}

/**
 * A tela `#pendencias` (nao e o card): cabecalho proprio na view e o corpo
 * completo aqui, com o rascunho de item novo separado do card do aside.
 *
 * `null` (motor sem pendencias) deixa o motivo na tela quando ela esta aberta
 * por URL (`#pendencias` no F5).
 */
function pintarTela(dados) {
  const alvo = porId("pendencias-tela");
  const disponivel = Boolean(dados && dados.enabled);
  if (!disponivel) {
    const linhaResumo = porId("pendencias-resumo");
    if (linhaResumo && "textContent" in linhaResumo) linhaResumo.textContent = "";
    alvo.replaceChildren(el("p", { class: "dica" },
      estado.erro || "este motor não expõe as pendências"));
    return;
  }
  const grupos = Array.isArray(dados.groups) ? dados.groups : [];
  const linhaResumo = porId("pendencias-resumo");
  if (linhaResumo && "textContent" in linhaResumo) {
    linhaResumo.textContent = resumo(dados, grupos);
  }
  alvo.replaceChildren(corpo(dados, { local: "tela" }));
}

/**
 * O card do aside.
 *
 * Clicar no cabecalho ABRE A TELA `#pendencias` (como o card de automacoes):
 * no aside de 320px a lista fica apertada, e a tela tem o espaco para ler
 * todos os estados, o repo de cada projeto e o campo de item novo. O botao
 * "recolher" abre/fecha a lista aqui dentro; o cabecalho so navega.
 */
function cardDoAside(dados) {
  const grupos = Array.isArray(dados.groups) ? dados.groups : [];
  const aberto = estado.abertura.card !== false;

  const alternar = () => {
    estado.abertura.card = !estado.abertura.card;
    pintarCard();
  };
  const atualizar = el("button", {
    class: "pill",
    type: "button",
    title: "ler os arquivos .md das pendências e atualizar a lista",
    onclick: (evento) => sincronizar(evento.currentTarget),
  }, "atualizar");
  // O MESMO construtor dos outros cards (`Aya.cartao`, no `shared.js`): a
  // seta e a primeira, o titulo e o alvo que abre a tela e a acao fica na
  // direita.
  return cartao({
    id: "pendencias-card",
    titulo: rotulo,
    resumo: resumoCurto(dados),
    aberto,
    aoAlternar: alternar,
    aoAbrir: () => irParaTela("#pendencias"),
    rotuloAbrir: "abrir as pendências na tela inteira",
    acoes: [atualizar],
    corpo: aberto ? corpo(dados, { local: "card" }) : null,
  });
}

/**
 * Corpo (compartilhado pelo card e pela tela `#pendencias`): aviso de worker
 * desligado, um collapsible por projeto, o campo de item novo e a nota da
 * limpeza de 7 dias. O `local` existe porque cada pele tem o seu rascunho e o
 * seu aberto/fechado.
 */
function corpo(dados, { local }) {
  const grupos = Array.isArray(dados.groups) ? dados.groups : [];
  const worker = dados.worker || {};
  const rascunho = estado.rascunho[local];
  // A tela tem espaco: o campo de item novo pode citar o repo do projeto.
  const naTela = local !== "card";
  // O seletor tem os projetos mapeados **e** os grupos que existem no card
  // (pagina sem repo aparece aqui para a pessoa definir o repositorio).
  const doMapa = Object.keys(dados.projetos || dados.repos || {});
  const doCard = grupos.map((grupo) => texto(grupo.project || "")).filter(Boolean);
  const projetos = [...new Set([...doMapa, ...doCard])];
  if (!rascunho.projeto && projetos.length) rascunho.projeto = projetos[0];
  const seletorProjeto = el("select", {
    id: "pendencias-projeto-" + local,
    title: "projeto do item novo",
    onchange: (evento) => {
      rascunho.projeto = evento.target.value;
      pintar(estado.dados);
    },
  }, (projetos.length ? projetos : ["chat"]).map((nome) =>
    el("option", {
      value: nome,
      ...(nome === rascunho.projeto ? { selected: "selected" } : {}),
    }, nome)));
  const entradaNova = el("input", {
    id: "pendencias-novo-" + local,
    type: "text",
    value: rascunho.texto,
    placeholder: "novo item…",
    "aria-label": "novo item das pendências",
    oninput: (evento) => { rascunho.texto = evento.target.value; },
  });
  // Nivel de raciocinio do item novo: a mesma tag que o `.md` carrega (`[medio]`).
  const seletorNivel = el("select", {
    id: "pendencias-nivel-" + local,
    title: "nível de raciocínio do item novo (vai como --thinking para o pi)",
    onchange: (evento) => { rascunho.tamanho = evento.target.value; },
  }, Object.entries(NIVEIS).map(([valor, rotuloNivel]) =>
    el("option", {
      value: valor,
      ...(texto(rascunho.tamanho) === valor ? { selected: "selected" } : {}),
    }, rotuloNivel)));
  // "Projeto": cria/edita o projeto. Fica no próprio formulário porque é o
  // caminho para transformar um `.md` solto num projeto de verdade (com tipo,
  // executor, repo ou pasta) sem editar o TOML na mão.
  const projeto = estado.projeto;
  const campo = (chave, rotuloCampo) => el("input", {
    id: "pendencias-proj-" + chave + "-" + local,
    type: "text",
    value: texto(projeto[chave]),
    placeholder: rotuloCampo,
    title: rotuloCampo,
    "aria-label": rotuloCampo,
    oninput: (evento) => { projeto[chave] = evento.target.value; },
  });
  const seletorTipo = el("select", {
    id: "pendencias-proj-tipo-" + local,
    title: "o que este projeto é",
    onchange: (evento) => {
      projeto.tipo = evento.target.value;
      // Sugere o executor do tipo (a pessoa pode trocar depois).
      if (!projeto.executor) {
        projeto.executor = ["automacao", "conteudo"].includes(projeto.tipo)
          ? "pasta" : projeto.tipo === "manual" ? "manual" : "pr";
      }
      pintar(estado.dados);
    },
  }, Object.entries(TIPOS).map(([valor, rotuloTipo]) =>
    el("option", {
      value: valor,
      ...(texto(projeto.tipo) === valor ? { selected: "selected" } : {}),
    }, rotuloTipo)));
  const seletorExecutor = el("select", {
    id: "pendencias-proj-executor-" + local,
    title: "o que acontece quando um item é despachado",
    onchange: (evento) => {
      projeto.executor = evento.target.value;
      pintar(estado.dados);
    },
  }, Object.entries(EXECUTORES).map(([valor, rotuloExecutor]) =>
    el("option", {
      value: valor,
      ...(texto(projeto.executor) === valor ? { selected: "selected" } : {}),
    }, rotuloExecutor)));
  // Detectar: cola uma pasta (ou um repo) e o motor lê o `git remote` da pasta
  // para preencher nome + repo. Não grava nada -- a pessoa confere e salva.
  const entradaDetect = el("input", {
    id: "pendencias-detect-" + local,
    type: "text",
    value: estado.detect || "",
    placeholder: "~/GitHub/aya ou dono/repo (detectar)",
    title: "cole uma pasta local ou um repositório: o campo se completa sozinho",
    "aria-label": "detectar projeto pela pasta ou repositório",
    oninput: (evento) => { estado.detect = evento.target.value; },
  });
  const detectar = async () => {
    const valor = entradaDetect.value.trim();
    if (!valor) return;
    try {
      const sugerido = await api("/pendencias/detect", {
        method: "POST",
        body: JSON.stringify({
          pasta: valor.includes("/") && !valor.includes(" ") ? valor : "",
          repo: valor.includes("/") ? valor : "",
        }),
      });
      Object.assign(projeto, {
        nome: sugerido.nome || projeto.nome,
        repo: sugerido.repo || projeto.repo,
        pasta: sugerido.pasta || projeto.pasta,
        executor: sugerido.executor || projeto.executor,
      });
      aviso("success", "projeto detectado: " + (sugerido.nome || valor)
        + (sugerido.repo ? " (" + sugerido.repo + ")" : ""));
      pintar(estado.dados);
    } catch (erro) {
      if (erro.status === 401) return tratar401(erro);
      aviso("error", "não consegui detectar: " + texto(erro.message));
    }
  };
  entradaDetect.addEventListener("keydown", (evento) => {
    if (evento.key === "Enter") { evento.preventDefault(); detectar(); }
  });
  const salvarProjeto = async () => {
    const nome = texto(projeto.nome).trim();
    if (!nome) { aviso("error", "informe o nome do projeto"); return; }
    try {
      const resposta = await api("/pendencias/project", {
        method: "POST",
        body: JSON.stringify({
          nome,
          tipo: projeto.tipo,
          executor: projeto.executor,
          repo: texto(projeto.repo).trim(),
          pasta: texto(projeto.pasta).trim(),
          descricao: texto(projeto.descricao).trim(),
        }),
      });
      estado.projetoAberto = false;
      rascunho.projeto = nome;
      aviso("success", resposta.saved === false
        ? nome + " salvo só neste processo (config não gravável)"
        : nome + " salvo (config.toml + " + (resposta.path || ".md") + ")");
      await carregar();
    } catch (erro) {
      if (erro.status === 401) return tratar401(erro);
      aviso("error", "não consegui salvar o projeto: " + texto(erro.message));
    }
  };
  const corpoProjeto = estado.projetoAberto
    ? el("div", { class: "projeto-novo" },
        el("div", { class: "linha" },
          campo("nome", "nome do projeto"),
          seletorTipo,
          seletorExecutor),
        el("div", { class: "linha" },
          campo("repo", "dono/repo (executor pr)"),
          campo("pasta", "pasta local (executor pasta)")),
        el("div", { class: "linha" },
          entradaDetect,
          el("button", { class: "pill", type: "button", onclick: detectar },
            "detectar")),
        el("div", { class: "linha" },
          campo("descricao", "o que é este projeto (vai para o .md)"),
          el("button", { class: "pill", type: "button", onclick: salvarProjeto },
            "salvar projeto"),
          el("button", {
            class: "pill",
            type: "button",
            onclick: () => {
              estado.projetoAberto = false;
              pintar(estado.dados);
            },
          }, "cancelar")))
    : null;
  const alternarProjeto = () => {
    estado.projetoAberto = !estado.projetoAberto;
    // Preenche o formulário com o projeto que está selecionado: editar (e não
    // recriar) é o caso comum.
    if (estado.projetoAberto) {
      const atual = (dados.projetos || {})[seletorProjeto.value] || {};
      Object.assign(projeto, {
        nome: atual.name || seletorProjeto.value || "",
        tipo: atual.tipo || "codigo",
        executor: atual.executor || "",
        repo: atual.repo || "",
        pasta: atual.pasta || "",
        descricao: "",
      });
    }
    pintar(estado.dados);
  };
  const adicionar = async () => {
    const valor = entradaNova.value.trim();
    if (!valor) return;
    entradaNova.value = "";
    rascunho.texto = "";
    try {
      await api("/pendencias/add", {
        method: "POST",
        body: JSON.stringify({
          text: valor,
          project: seletorProjeto.value,
          size: texto(rascunho.tamanho),
        }),
      });
      aviso("success", "item adicionado às pendências.");
      await carregar();
    } catch (erro) {
      if (erro.status === 401) return tratar401(erro);
      rascunho.texto = valor; // devolve o texto para nao perder o que foi digitado
      aviso("error", "não consegui adicionar: " + texto(erro.message));
    }
  };
  entradaNova.addEventListener("keydown", (evento) => {
    if (evento.key === "Enter") { evento.preventDefault(); adicionar(); }
  });
  return el("div", { class: "pendencias-card" + (naTela ? " pendencias-tela" : "") },
    worker.enabled === false
      ? el("div", { class: "notice warning" }, texto(dados.reason || "pendências desligadas"))
      : null,
    grupos.length
      ? grupos.map((grupo) => grupoDoProjeto(grupo, { local }))
      : el("p", { class: "vazio" },
          "nenhum item ainda: clique em atualizar (lê os arquivos .md) ou adicione um item abaixo."),
    el("div", { class: "novo" }, seletorProjeto, entradaNova, seletorNivel,
      el("button", { class: "pill", type: "button", onclick: adicionar }, "adicionar")),
    // O formulario de projeto mora SO na tela cheia (#pendencias): no aside de
    // 320px ele empurrava a lista e os campos ficavam inutilizaveis. O card
    // continua sendo o caminho para *itens*; para projeto, a tela.
    naTela
      ? [
          el("div", { class: "projeto-acoes" },
            el("button", { class: "pill", type: "button", onclick: alternarProjeto },
              estado.projetoAberto ? "fechar projeto" : "novo/editar projeto")),
          corpoProjeto,
        ]
      : null,
    dados.prune_days
      ? el("p", { class: "dica" },
          "concluídos somem em " + dados.prune_days + " dias.")
      : null,
  );
}

/* ------------------------------------------------------------ contrato --- */

export const estilo = `/* Pendências: o card usa \`.cartao\` do \`ui.css\` (o mesmo primitivo
   do motor, das automacoes e do Second Brain); aqui so o corpo, um
   collapsible por projeto. */
/* Sem flex-wrap: o cabecalho do card tem de caber numa linha so, como os
   outros tres. Quem cede e o texto (.titulo/.resumo cortam com
   reticencias), nao a linha.
   ATENCAO ao seletor: o root do card e' o \`.cartao\` do \`shared.js\` (com o id
   \`pendencias-card\`); a classe \`.pendencias-card\` fica no CORPO. Por isso o
   cabecalho (.topo) e' alcancado pelo ID — com a classe, nenhuma destas
   regras casava e o titulo virava "Pendênc...". */
#pendencias-card .topo { flex-wrap: nowrap; }
/* Aside estreito: o resumo pode quebrar em duas linhas em vez de virar
   reticencias, e o nome do repo sai (fica no title do summary). */
aside .pendencias-card details.projeto .repo { display: none; }
/* O "atualizar" e uma ferramenta: nao empurra o resumo, fica na ponta. */
#pendencias-card .topo .pill { flex-shrink: 0; }
#pendencias-card .topo button.pill { margin-left: 0; }
/* No card do aside falta espaco para os dois: o TITULO tem prioridade (nunca
   corta) e quem encolhe e o resumo, que corta com reticencias — o texto
   completo esta no atributo title. */
aside #pendencias-card .topo .titulo { flex: 0 0 auto; }
aside #pendencias-card .topo .resumo {
  flex: 1 1 auto; min-width: 3ch; max-width: none; text-align: right;
}
.pendencias-card details.projeto {
  border: 1px solid var(--line); border-radius: 10px; background: var(--bg);
}
.pendencias-card details.projeto > summary {
  display: flex; align-items: center; gap: 8px; padding: 7px 10px;
  cursor: pointer; list-style: none; font-size: 13px; font-weight: 600;
}
.pendencias-card details.projeto > summary::-webkit-details-marker { display: none; }
.pendencias-card details.projeto > summary::before { content: "▸"; color: var(--dim); }
.pendencias-card details.projeto[open] > summary::before { content: "▾"; }
.pendencias-card details.projeto .repo { font-family: var(--mono); font-size: var(--fs-xs);
                                      color: var(--dim); font-weight: 400;
                                      overflow: hidden; text-overflow: ellipsis;
                                      white-space: nowrap; min-width: 0; }
/* Projeto sem mapeamento de repo/pasta: o despacho recusa ate definir. */
.pendencias-card details.projeto .repo.falta { color: var(--err); }
.pendencias-card details.projeto > summary > .titulo {
  flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap;
}
.pendencias-card .contagem { margin-left: auto; min-width: 0; display: flex; gap: 8px;
                           overflow: hidden; white-space: nowrap;
                           font-family: var(--mono); font-size: var(--fs-xs); }
.pendencias-card .contagem .erro-contagem { color: var(--err); }
.pendencias-card ul { list-style: none; margin: 0; padding: 4px 10px 10px; display: flex;
                   flex-direction: column; gap: 6px; }
/* Cada item e' um bloco de 3 linhas (titulo, meta, acoes) que se adapta. */
.pendencias-card li { display: flex; flex-direction: column; gap: 4px;
                   font-size: 13px; padding: 8px 10px; border-radius: 8px;
                   background: var(--panel); }
/* Tela aberta: mais ar entre as linhas do item. */
.pendencias-card.pendencias-tela li .item-cabecalho,
.pendencias-card.pendencias-tela li .item-meta,
.pendencias-card.pendencias-tela li .item-acoes { gap: 10px; }
.pendencias-card.pendencias-tela li .item-cabecalho { margin-bottom: 2px; }
.pendencias-card.pendencias-tela li .item-acoes { margin-top: 2px; }
.pendencias-card li .item-cabecalho {
  display: flex; align-items: center; gap: 8px; min-width: 0;
}
.pendencias-card li .item-cabecalho .texto {
  flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap; font-weight: 500;
}
.pendencias-card li .item-meta {
  display: flex; flex-wrap: wrap; align-items: center; gap: 6px;
  min-width: 0; color: var(--dim);
}
.pendencias-card li .item-meta small {
  font-family: var(--mono); font-size: var(--fs-xs);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0;
}
.pendencias-card li .item-meta .nivel {
  font-size: var(--fs-xs); border: 1px solid var(--line); border-radius: 999px;
  padding: 0 6px;
}
.pendencias-card li .item-meta .erro {
  flex: 1 1 100%; color: var(--err); font-size: var(--fs-xs);
  overflow-wrap: anywhere;
}
.pendencias-card li .item-acoes {
  display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
}
.pendencias-card li .acao-principal {
  font-weight: 600; padding: 2px 10px;
}
.pendencias-card li .acao-principal:hover {
  border-color: var(--accent); color: var(--accent);
}
.pendencias-card li .pill.icone {
  padding: 2px 8px; font-size: var(--fs-xs);
}
.pendencias-card li .menu-acoes {
  padding: 2px 8px; font-size: var(--fs-xs);
  background: var(--bg); color: var(--fg); border: 1px solid var(--line);
  border-radius: var(--raio-total); cursor: pointer;
}
.pendencias-card li select.nivel-sel {
  padding: 1px 4px; font-size: var(--fs-xs);
  border-radius: 6px; border: 1px solid var(--line);
  background: var(--bg); color: var(--dim);
}
.pendencias-card li .pr { font-size: var(--fs-xs); color: var(--accent-txt); }
/* Na tela propria (#pendencias) o corpo nao e um cartao: ja esta dentro de uma
   view com padding e cada projeto tem a sua borda. */
.pendencias-card.pendencias-tela { border: 0; padding: 0; background: none; }
/* Projetos na tela aberta precisam de ar: sem isso eles grudam uns nos outros. */
.pendencias-card.pendencias-tela details.projeto { margin-bottom: 14px; }
.pendencias-card.pendencias-tela details.projeto:last-child { margin-bottom: 0; }
.pendencias-card.pendencias-tela ul { gap: 10px; padding: 10px 12px 14px; }
.pendencias-card.pendencias-tela li { gap: 10px; padding: 12px 14px; }
/* Na tela (#pendencias) nao ha cabecalho de card: o header.tela do nucleo
   mostra o titulo e os botoes. */
.pendencias-card .novo { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
/* Tela aberta: o form de novo item ganha uma caixa propria, separado da lista. */
.pendencias-card.pendencias-tela .novo {
  margin-top: 14px; padding: 14px; gap: 10px;
  border: 1px solid var(--line); border-radius: 10px; background: var(--panel);
}
.pendencias-card.pendencias-tela .novo input { flex: 1 1 20ch; }
.pendencias-card.pendencias-tela .projeto-acoes {
  margin-top: 14px; padding-top: 14px;
  border-top: 1px solid var(--line);
}
/* Aside estreito: o campo ocupa a linha toda; seletor e botao dividem a de
   baixo, sem cortar o "adicionar" na borda. */
aside .pendencias-card .novo input { order: -1; flex: 1 1 100%; }
aside .pendencias-card .novo select { flex: 1 1 auto; min-width: 0; }
.pendencias-card .novo select { padding: 5px 8px; border-radius: 8px; border: 1px solid var(--line);
                             background: var(--bg); color: var(--fg); font: inherit; font-size: 12px; }
.pendencias-card .novo input { flex: 1 1 10ch; min-width: 0; padding: 6px 9px; border-radius: 8px;
                            border: 1px solid var(--line); background: var(--bg); color: var(--fg);
                            font: inherit; font-size: 12.5px; }
/* Executor no summary do projeto: diz o que "executar" vai fazer. */
.pendencias-card details.projeto > summary .executor {
  font-family: var(--mono); font-size: 10px; color: var(--dim);
  border: 1px solid var(--line); border-radius: 999px; padding: 0 6px;
  flex-shrink: 0;
}
.pendencias-card details.projeto .descricao { margin: 0 10px 6px; font-size: 12px;
                                           color: var(--dim); white-space: pre-line; }
/* Formulario do projeto (novo/editar): tipo + executor + onde mora. */
.pendencias-card .projeto-acoes { display: flex; align-items: center; gap: 8px;
                               flex-wrap: wrap; }
.pendencias-card .projeto-acoes .dica { font-size: var(--fs-xs); }
.pendencias-card .projeto-novo { display: flex; flex-direction: column; gap: 6px;
                              border: 1px solid var(--line); border-radius: 10px;
                              padding: 8px; background: var(--bg); }
/* Tela aberta: mais ar no formulario de projeto. */
.pendencias-card.pendencias-tela .projeto-novo { gap: 12px; padding: 14px; }
.pendencias-card.pendencias-tela .projeto-novo .linha { gap: 10px; }
.pendencias-card .projeto-novo .linha { display: flex; gap: 6px; flex-wrap: wrap;
                                     align-items: center; }
.pendencias-card .projeto-novo input,
.pendencias-card .projeto-novo select {
  flex: 1 1 12ch; min-width: 0; padding: 5px 8px; border-radius: 8px;
  border: 1px solid var(--line); background: var(--panel); color: var(--fg);
  font: inherit; font-size: 12px;
}
aside .pendencias-card .projeto-novo .linha { flex-direction: column; align-items: stretch; }
.pendencias-card .vazio { font-size: 12px; color: var(--dim); }`;

/**
 * Monta a tela (uma vez) e adota as funcoes do chat.
 *
 * O nucleo nao injeta contexto por tela: as funcoes vem de `window.Aya`
 * (`shared.js`) e do `index.html` (`Aya.tela`, registrado no boot). Sem o
 * `index.html` (motor antigo, so o `.js`), nada quebra: os botoes do header
 * nao sao ligados e a tela mostra o aviso de indisponivel.
 */
export function montar() {
  const aya = window.Aya || {};
  el = aya.el || el;
  cartao = aya.cartao || cartao;
  texto = aya.texto || texto;
  api = aya.api || api;
  const tela = aya.tela || {};
  aviso = tela.aviso || aviso;
  tratar401 = tela.tratar401 || tratar401;
  irParaTela = tela.irParaTela || irParaTela;
  voltarAoChat = tela.voltarAoChat || voltarAoChat;
  $ = (seletor) => document.querySelector(seletor);
  // `porId` tolera o pedaco ausente: a tela roda mesmo sem o card no aside.
  porId = (valor) => document.getElementById(valor) || {
    innerHTML: "", textContent: "", hidden: true, value: "",
    replaceChildren() {}, addEventListener() {}, focus() {},
  };
  const atualizar = porId("pendencias-atualizar");
  if (atualizar.addEventListener) {
    atualizar.addEventListener("click", (evento) => sincronizar(evento.currentTarget));
  }
  const fechar = porId("pendencias-fechar");
  if (fechar.addEventListener) fechar.addEventListener("click", () => voltarAoChat());
  const voltar = porId("pendencias-chat");
  if (voltar.addEventListener) voltar.addEventListener("click", () => voltarAoChat());
}

/** Tela aberta pelo hash (`#pendencias`): carrega do motor e desenha. */
export function render() {
  carregar();
}

/** Card do aside: mesma leitura, sem depender da tela estar aberta. */
export function card() {
  carregar();
}

/** Eventos do SSE que interessam a esta tela. */
export const evento = {
  backlog: () => carregar(),
};
