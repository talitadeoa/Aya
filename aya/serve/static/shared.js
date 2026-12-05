/* Lógica compartilhada do web do `aya serve` (chat e Control Center).
 *
 * Sem framework e sem build. Exporta `window.Aya` com:
 *
 *   - `auth`      : sessão de cookie (`POST /session`), logout, token lembrado
 *   - `api`       : fetch same-origin com cookie, `Bearer` opcional e erro tipado
 *   - `instances` : lista de `instances.json`, seletor no header e troca de máquina
 *   - `header`    : pinta instância/modelo/provedor/chave mascarada/modo
 *   - `temas`     : paleta do web (`themes.css`), seletor do header e `localStorage`
 *
 * Regra de credencial (a mesma nos dois lados):
 *   1. O token (`AYA_SERVE_TOKEN` no chat, `AYA_CONTROL_TOKEN` no painel) só é
 *      enviado no `Authorization` para TROCAR por sessão. Depois disso quem
 *      autentica é o cookie `HttpOnly` — o JS não lê o nonce.
 *   2. Guardar o token no `localStorage` é opt-in explícito ("lembrar token
 *      neste navegador"). Desmarcado (padrão), nada do segredo fica no
 *      navegador: quando o cookie vence, a tela pede de novo.
 *   3. O token lembrado só serve para refazer a troca em silêncio; ele nunca
 *      aparece na URL e nunca é o que autentica cada requisição.
 */
(() => {
  "use strict";

  const CHAT = {
    nome: "chat",
    base: "",
    sessao: "/session",
    chaveToken: "aya.token",
    chaveLembrar: "aya.lembrar.chat",
  };
  const CONTROL = {
    nome: "control",
    base: "/control/api",
    sessao: "/control/api/session",
    chaveToken: "aya.control.token",
    chaveLembrar: "aya.lembrar.control",
  };
  const PERFIS = { chat: CHAT, control: CONTROL };

  const texto = (valor) => String(valor === null || valor === undefined ? "" : valor);

  /**
   * Seta do cabecalho de um cartao do aside: recolhe/expande o corpo.
   *
   * `stopPropagation` porque o cartao inteiro tambem e um botao (abre a tela
   * ou o menu); sem isso recolher o card navegaria junto.
   */
  function seta(aberto, aoAlternar, rotulo = "") {
    const botao = el("button", {
      class: "seta",
      type: "button",
      "aria-expanded": aberto ? "true" : "false",
      title: (aberto ? "recolher" : "expandir") + (rotulo ? " " + rotulo : ""),
    }, aberto ? "▾" : "▸");
    botao.addEventListener("click", (evento) => {
      evento.preventDefault();
      evento.stopPropagation();
      aoAlternar();
    });
    return botao;
  }

  /** Elemento com atributos, eventos e filhos (o mesmo helper do painel). */
  function el(tag, attrs = {}, ...filhos) {
    const no = document.createElement(tag);
    for (const [chave, valor] of Object.entries(attrs)) {
      if (valor === null || valor === undefined || valor === false) continue;
      if (chave === "class") no.className = valor;
      else if (chave === "html") no.innerHTML = valor;
      else if (chave === "text") no.textContent = valor;
      else if (chave.startsWith("on")) no.addEventListener(chave.slice(2), valor);
      else no.setAttribute(chave, valor);
    }
    // `flat(Infinity)`: listas de listas (grupos do backlog) viram filhos, e
    // nunca o texto "[object HTMLDetailsElement]".
    for (const filho of filhos.flat(Infinity)) {
      if (filho === null || filho === undefined || filho === false) continue;
      no.append(filho instanceof Node ? filho : document.createTextNode(String(filho)));
    }
    return no;
  }

  /* ------------------------------------------------------------- armazenamento */
  const auth = {
    perfil(nome) {
      return PERFIS[nome] || CHAT;
    },

    /** O token foi guardado neste navegador? (opt-in) */
    lembrado(nome = "chat") {
      const p = auth.perfil(nome);
      return localStorage.getItem(p.chaveLembrar) === "1";
    },

    /** Token lembrado ("" quando não há ou quando a pessoa não quis lembrar). */
    token(nome = "chat") {
      const p = auth.perfil(nome);
      if (!auth.lembrado(nome)) return "";
      return localStorage.getItem(p.chaveToken) || "";
    },

    /** Lembra/esquece o token. `false` apaga também o que estava guardado. */
    lembrar(nome, ligado, segredo) {
      const p = auth.perfil(nome);
      if (!ligado) {
        localStorage.removeItem(p.chaveToken);
        localStorage.removeItem(p.chaveLembrar);
        return;
      }
      localStorage.setItem(p.chaveLembrar, "1");
      if (segredo !== undefined && segredo !== null) {
        localStorage.setItem(p.chaveToken, segredo);
      }
    },

    /** Esquece o token e encerra a sessão no servidor (idempotente). */
    async sair(nome = "chat") {
      const p = auth.perfil(nome);
      auth.lembrar(nome, false, "");
      try {
        await fetch(p.sessao, { method: "DELETE", credentials: "same-origin" });
      } catch (_) {
        /* sem rede: o cookie sai do navegador do mesmo jeito que o token local */
      }
    },

    /** Existe prova válida agora? Pergunta ao servidor (não confia em cache). */
    async sessao(nome = "chat") {
      const p = auth.perfil(nome);
      try {
        const resposta = await fetch(p.sessao, { credentials: "same-origin" });
        if (!resposta.ok) return false;
        const corpo = await resposta.json().catch(() => ({}));
        return Boolean(corpo && corpo.authenticated);
      } catch (_) {
        return false;
      }
    },

    /** Troca o token por cookie de sessão. Devolve true se deu certo. */
    async entrar(nome, segredo) {
      const p = auth.perfil(nome);
      const valor = texto(segredo).trim();
      if (!valor) return false;
      try {
        const resposta = await fetch(p.sessao, {
          method: "POST",
          credentials: "same-origin",
          headers: { Authorization: "Bearer " + valor, "Content-Type": "application/json" },
          body: "{}",
        });
        return resposta.ok;
      } catch (_) {
        return false;
      }
    },
  };

  /* -------------------------------------------------------------------- temas */
  /**
   * Paleta do web. O CSS vive em `/static/themes.css` (um bloco `[data-theme]`
   * por tema, as mesmas cores do app Agenda); aqui só ficam os rótulos, o
   * `localStorage` e o seletor do header.
   *
   * "Claro do sistema" e "Escuro do sistema" não têm `data-theme`: sem o
   * atributo valem os blocos `:root`/`prefers-color-scheme` do CSS — é o
   * comportamento de quem nunca abriu o seletor.
   */
  const TEMAS = [
    { id: "sistema", rotulo: "Como o sistema", tom: "auto" },
    { id: "catppuccin-light", rotulo: "Catppuccin Latte", tom: "light" },
    { id: "dracula-light", rotulo: "Dracula Claro", tom: "light" },
    { id: "golden-hour", rotulo: "Golden Hour", tom: "light" },
    { id: "catppuccin", rotulo: "Catppuccin Mocha", tom: "dark" },
    { id: "obsidian-forge", rotulo: "Forja Obsidiana", tom: "dark" },
    { id: "dracula-night", rotulo: "Dracula", tom: "dark" },
    { id: "midnight", rotulo: "Meia-noite", tom: "dark" },
  ];
  const CHAVE_TEMA = "aya.tema";

  const temas = {
    lista: TEMAS,

    /** Tema gravado neste navegador (`""` quando nunca escolheu). */
    atual() {
      try {
        const guardado = localStorage.getItem(CHAVE_TEMA) || "";
        return temas.existe(guardado) ? guardado : "";
      } catch (_) {
        return "";
      }
    },

    existe(id) {
      return TEMAS.some((tema) => tema.id === id) && id !== "sistema";
    },

    /**
     * Aplica o tema no documento. Sem `id` (ou `"sistema"`), remove o
     * `data-theme` e o CSS volta a seguir o `prefers-color-scheme` (o
     * `color-scheme` de cada bloco em `themes.css` acompanha).
     */
    aplicar(id) {
      const raiz = document.documentElement;
      const escolhido = temas.existe(id) ? id : "";
      if (escolhido) raiz.dataset.theme = escolhido;
      else delete raiz.dataset.theme;
      return escolhido;
    },

    /** Aplica e grava (opt-in do navegador, não do servidor: é só cor). */
    escolher(id) {
      const escolhido = temas.aplicar(id);
      try {
        if (escolhido) localStorage.setItem(CHAVE_TEMA, escolhido);
        else localStorage.removeItem(CHAVE_TEMA);
      } catch (_) {
        /* navegador sem storage: o tema vale só nesta página */
      }
      return escolhido;
    },

    /**
     * Seletor do header (`<select class="pill temas">`). Devolve o elemento;
     * quem chama não precisa de CSS próprio (a classe `.pill` já existe nas
     * duas telas).
     */
    seletor() {
      const atual = temas.atual() || "sistema";
      const select = el(
        "select",
        {
          class: "pill temas",
          id: "seletor-tema",
          title: "tema da interface (fica só neste navegador)",
          "aria-label": "tema da interface",
        },
        TEMAS.map((tema) =>
          el("option", { value: tema.id, selected: tema.id === atual }, tema.rotulo),
        ),
      );
      select.addEventListener("change", () => temas.escolher(select.value));
      return select;
    },
  };

  /* ----------------------------------------------------------------- chamadas */
  /** fetch same-origin com cookie; `Bearer` só se houver token (fallback). */
  async function api(caminho, opcoes = {}) {
    // `base`/`perfil`/`bearer` são nossas, não do fetch: saem do init.
    const { base = "", perfil, bearer, ...init } = opcoes;
    const nome = perfil || (base.startsWith("/control") ? "control" : "chat");
    const segredo = bearer === false ? "" : auth.token(nome);
    const cabecalhos = {
      ...(segredo ? { Authorization: "Bearer " + segredo } : {}),
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...(init.headers || {}),
    };
    const resposta = await fetch(base + caminho, {
      ...init,
      credentials: "same-origin",
      headers: cabecalhos,
    });
    let corpo = null;
    const tipo = resposta.headers.get("Content-Type") || "";
    try {
      corpo = tipo.includes("application/json") ? await resposta.json() : await resposta.text();
    } catch (_) {
      corpo = null;
    }
    if (!resposta.ok) {
      const detalhe = (corpo && (corpo.message || corpo.error)) || resposta.statusText;
      const erro = new Error(`${resposta.status}: ${detalhe}`);
      erro.status = resposta.status;
      erro.corpo = corpo;
      throw erro;
    }
    return corpo;
  }

  /* --------------------------------------------------------------- instâncias */
  const instances = {
    lista: [],

    /** Carrega `/instances` (público). Falha = lista vazia, nunca exceção. */
    async carregar() {
      try {
        const dados = await api("/instances");
        instances.lista = Array.isArray(dados && dados.instances) ? dados.instances : [];
      } catch (_) {
        instances.lista = [];
      }
      return instances.lista;
    },

    atual() {
      return instances.lista.find((item) => item.current) || null;
    },

    /** Trocar de instância é navegação: cookie é por origem (SameSite=Strict). */
    trocar(id) {
      const alvo = instances.lista.find((item) => item.id === id);
      if (!alvo || alvo.current) return false;
      window.location.href = alvo.url + (window.location.pathname === "/control" ? "/control" : "/");
      return true;
    },

    /**
     * Seletor do header. Sem `instances.json`, devolve null (a tela segue sem
     * seletor, mostrando só o nome de quem está respondendo).
     */
    seletor(onTrocar) {
      if (!instances.lista.length) return null;
      const atual = instances.atual();
      const select = el(
        "select",
        { class: "pill instancias", title: "trocar de instância (o cookie é por endereço)" },
        instances.lista.map((item) =>
          el(
            "option",
            { value: item.id, selected: item.current },
            `${item.online === false ? "○" : "●"} ${item.name}${item.online === false ? " (offline)" : ""}`,
          ),
        ),
        !atual ? el("option", { value: "", selected: true }, "instância atual") : null,
      );
      select.addEventListener("change", () => {
        if (onTrocar) onTrocar(select.value);
        else instances.trocar(select.value);
      });
      const aviso = el(
        "span",
        { class: "dica instancia-status", title: "status medido pelo servidor" },
        instances.lista
          .filter((item) => item.online === false)
          .map((item) => `${item.name}: offline`)
          .join(" · "),
      );
      return el("span", { class: "instancia" }, select, aviso);
    },
  };

  /* ------------------------------------------------------ card do aside --- */
  /**
   * Card da coluna lateral. UM padrao para os quatro (motor, automacoes,
   * Second Brain, backlog).
   *
   * O desenho vinha se repetindo com quatro variacoes: a seta aparecia em
   * posicoes diferentes, o "abrir a tela" era um botao no backlog e o card
   * inteiro nos outros, o Second Brain nao tinha cabecalho nenhum (a seta era
   * injetada depois, num `<span>` vazio), e so o backlog tinha um `pill` de
   * acao. O resultado era uma coluna sem linguagem comum.
   *
   * Contrato (tudo opcional menos `titulo`):
   *
   *   titulo     texto do cabecalho
   *   resumo     contagem/estado, mono e encostado na direita
   *   aberto     estado do recolher (default: aberto)
   *   aoAlternar clique na seta (sem ele, o card nao recolhe)
   *   aoAbrir    clique no titulo/Enter (sem ele, o cabecalho nao navega)
   *   rotuloAbrir  "abrir o backlog na tela inteira" (title do alvo)
   *   acoes      lista de `<button>` a direita, depois do resumo
   *   corpo      o conteudo (omitido quando recolhido)
   *
   * Ordem fixa do cabecalho: `seta · titulo · resumo · acoes`. A seta e sempre
   * a primeira; a acao de abrir e o titulo (`role=button` + teclado), nunca um
   * segundo controle concorrente.
   */
  function cartao(opcoes = {}) {
    const {
      titulo, resumo, aberto = true, aoAlternar, aoAbrir, rotuloAbrir,
      acoes = [], corpo, id,
    } = opcoes;
    const cabecalho = el("div", { class: "topo" });

    if (typeof aoAlternar === "function") {
      cabecalho.append(seta(aberto, aoAlternar, titulo));
    }

    const alvo = el("span", { class: "titulo" }, titulo || "");
    if (typeof aoAbrir === "function") {
      // O cabecalho que navega e um alvo de verdade: teclado (Enter/Espaco) e
      // leitor de tela (role=button), nao um `onclick` solto no `<span>`.
      alvo.classList.add("abrir");
      alvo.setAttribute("role", "button");
      alvo.setAttribute("tabindex", "0");
      if (rotuloAbrir) alvo.title = rotuloAbrir;
      alvo.addEventListener("click", aoAbrir);
      alvo.addEventListener("keydown", (evento) => {
        if (evento.key !== "Enter" && evento.key !== " ") return;
        evento.preventDefault();
        aoAbrir();
      });
    }
    cabecalho.append(alvo);

    if (resumo) {
      cabecalho.append(el("span", { class: "resumo", title: texto(resumo) }, resumo));
    }
    for (const acao of acoes.flat(Infinity)) {
      if (acao) cabecalho.append(acao);
    }

    const classes = ["cartao"];
    if (!aberto) classes.push("recolhido");
    return el(
      "div",
      // `id` e atributo (o `id` do DOM), nao classe: o backlog e a busca
      // precisam achar o card depois (`#backlog-card`, `#busca-card`).
      { class: classes.join(" "), id: id || null },
      cabecalho,
      aberto && corpo ? el("div", { class: "corpo" }, corpo) : null,
    );
  }

  /* ------------------------------------------------------------------- header */
  // Rotulo do nivel de raciocinio (`agent.thinking`). "" = padrao do provedor:
  // nao mandar `reasoning_effort`/`budget_tokens` nenhum e o que faz o gateway
  // escolher sozinho. Os mesmos rotulos do painel (`THINKING_LABELS`).
  const THINKING = [
    { key: "", label: "padrão" },
    { key: "off", label: "sem raciocínio" },
    { key: "leve", label: "leve" },
    { key: "medio", label: "médio" },
    { key: "alto", label: "alto" },
  ];

  const header = {
    /**
     * Pinta nome da instância, modelo, provedor, chave mascarada e modo.
     * `alvos` são ids/seletores; o que não existir é ignorado.
     */
    pintar(engine, alvos = {}) {
      const dados = engine || {};
      const instancia = dados.instance || {};
      const set = (seletor, valor, titulo) => {
        if (!seletor) return;
        const no = typeof seletor === "string" ? document.querySelector(seletor) : seletor;
        if (!no) return;
        no.textContent = texto(valor);
        if (titulo !== undefined) no.title = texto(titulo);
      };
      set(alvos.instancia, instancia.name || "", instancia.url || "");
      set(alvos.modelo, dados.model || "—", "modelo ativo");
      set(alvos.provedor, dados.provider || "", "provedor ativo");
      const chave = dados.masked || (dados.has_key ? "(chave oculta)" : "sem chave");
      set(alvos.chave, chave, "a chave nunca aparece inteira");
      set(alvos.modo, dados.mode || "", "modo (persona) ativo");
      return { instancia, chave };
    },

    /** Quadro lateral com o estado do motor (modelo, provedor, chave, modo).
     *
     * O cartao e o botao: um clique abre o dialog `#motor-config` (provedor,
     * modelo, chave e nivel de raciocinio). Quem decide o que fazer com o
     * clique e a tela — aqui so o `<button>` e o conteudo.
     *
     * O cabecalho tem a seta de recolher (`opcoes.aberto` + `opcoes.aoAlternar`):
     * recolhido, o cartao fica so com o titulo e o modelo, e o aside deixa de
     * ser uma parede de texto.
     */
    cartao(engine, opcoes = {}) {
      const dados = engine || {};
      const aberto = opcoes.aberto !== false;
      const linha = (rotulo, valor) =>
        el("div", { class: "linha-info" }, el("span", { class: "dica" }, rotulo), el("span", {}, valor || "—"));
      const nivel = THINKING.find((item) => item.key === (dados.thinking || "")) || THINKING[0];
      // Mesmo primitivo dos outros cards (`cartao`): seta, titulo, resumo e
      // corpo na mesma ordem. O clique que abre o menu fica no titulo
      // (`opcoes.aoAbrir`), nao no card inteiro — igual ao "abrir a tela" do
      // backlog.
      return cartao({
        titulo: "motor",
        // Recolhido, o resumo e o modelo (o card fica com uma linha util).
        resumo: aberto ? "" : dados.model || "",
        aberto,
        aoAlternar: opcoes.aoAlternar,
        aoAbrir: opcoes.aoAbrir,
        rotuloAbrir: opcoes.rotuloAbrir || "provedor, modelo, chave e raciocínio",
        corpo: [
          linha("modelo", dados.model),
          linha("provedor", dados.provider_label || dados.provider),
          linha("chave", dados.masked || (dados.has_key ? "(oculta)" : "sem chave")),
          linha("raciocínio", nivel.key ? nivel.label : "padrão"),
          linha("modo", dados.mode),
        ],
      });
    },

    /** Lista de niveis de raciocinio (`[{key,label}]`), do padrao ao alto. */
    thinking: THINKING,
  };

  window.Aya = { api, auth, cartao, el, header, instances, seta, temas, texto };
})();
