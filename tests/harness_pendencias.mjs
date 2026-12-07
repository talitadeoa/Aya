// Simula o navegador: importa `/static/pendencias.js` (tela do NUCLEO), monta,
// desenha, recarrega o card e reage ao evento `backlog` do SSE.
//
// O modulo le tudo de `window.Aya` (`shared.js` + o que o `index.html` poe em
// `Aya.tela`), entao o harness monta o namespace inteiro. `pintarMudancas`
// registra a ordem das chamadas: o realce tem de acontecer DEPOIS do redesenho
// (era o bug do card que so pulsava no F5).
const porId = new Map();
const erros = [];

class NoFalso {
  constructor(tag) {
    this.tag = tag; this.children = []; this.dataset = {}; this.style = {};
    this.classList = { add() {}, remove() {}, toggle() {}, contains() { return false; } };
    this._html = ""; this.hidden = false; this.textContent = ""; this.value = "";
    this.disabled = false; this.className = "";
  }
  set id(v) { this._id = v; porId.set(v, this); }
  get id() { return this._id; }
  get innerHTML() { return this._html; }
  set innerHTML(v) { this._html = String(v); }
  appendChild(f) { this.children.push(f); return f; }
  append(...f) { this.children.push(...f); }
  replaceChildren(...f) { this.children = f.flat(Infinity).filter(Boolean); }
  addEventListener() {} removeEventListener() {}
  remove() { porId.delete(this.id); }
  setAttribute(k, v) { this[k] = v; } getAttribute(k) { return this[k]; }
  // `querySelector("summary")` do grupo precisa de um no: no navegador ele
  // existe depois do `el("details", ...)`.
  querySelector(sel) {
    if (!this._filhosPorSeletor) this._filhosPorSeletor = {};
    if (!this._filhosPorSeletor[sel]) {
      const no = new NoFalso(sel);
      this._filhosPorSeletor[sel] = no;
    }
    return this._filhosPorSeletor[sel];
  }
  querySelectorAll() { return []; }
  focus() { globalThis.__foco = this.id; }
  closest() { return null; }
}
globalThis.HTMLElement = NoFalso;
globalThis.Node = NoFalso;
globalThis.document = {
  createElement: (tag) => new NoFalso(tag),
  getElementById: (id) => porId.get(id) || null,
  querySelector: (sel) => (sel.startsWith("#") ? porId.get(sel.slice(1)) || null : null),
  querySelectorAll: () => [],
  head: new NoFalso("head"),
  activeElement: null,
};
for (const id of ["pendencias-tela", "pendencias-resumo", "pendencias-atualizar",
                  "pendencias-chat", "pendencias-fechar", "pendencias-card"]) {
  const no = new NoFalso("div");
  no.id = id;
  porId.set(id, no);
}

const eventos = [];
const el = (tag, attrs, ...filhos) => {
  const no = new NoFalso(tag);
  for (const [chave, valor] of Object.entries(attrs || {})) {
    if (valor === null || valor === undefined || valor === false) continue;
    if (chave === "class") no.className = valor;
    else if (chave.startsWith("on")) no[chave] = valor;
    else no[chave] = valor;
  }
  if (attrs && attrs.id) porId.set(attrs.id, no);
  no.children = filhos.flat(Infinity).filter((x) => x !== null && x !== undefined);
  return no;
};

const rotas = [];
const Aya = {
  el,
  texto: (v) => String(v === null || v === undefined ? "" : v),
  api: async (rota) => {
    rotas.push(rota);
    if (rota === "/pendencias") {
      return {
        enabled: true,
        label: "tarefas",
        groups: [{
          project: "aya", repo: "eu/aya", title: "aya", open: true,
          needs_repo: false, counts: { pending: 1, pr: 1 },
          items: [
            { id: 1, title: "corrigir bug", status: "pending" },
            { id: 2, title: "pronto", status: "pr", pr_url: "https://x/1", pr_number: 1 },
          ],
        }],
        counts: { total: 2, pending: 1 }, repos: { aya: "eu/aya" }, projetos: {},
        worker: { enabled: true, running: true, processing: 1 }, prune_days: 7,
        fontes: ["/tmp/pendencias"],
      };
    }
    return { pages: 1, inserted: 2, updated: 0 };
  },
  cartao: (o) => {
    const no = new NoFalso("div");
    no.id = o.id || "";
    no.className = "cartao" + (o.aberto === false ? " recolhido" : "");
    const topo = new NoFalso("div");
    topo.className = "topo";
    topo.append(new NoFalso("span"), new NoFalso("span"));
    no.append(topo);
    if (o.aberto !== false && o.corpo) no.append(new NoFalso("div"));
    no.titulo = o.titulo;
    no.resumo = o.resumo;
    return no;
  },
  tela: {
    aviso: (nivel, texto) => eventos.push("aviso:" + nivel + ":" + texto),
    tratar401: () => eventos.push("401"),
    irParaTela: (hash) => eventos.push("navegar:" + hash),
    voltarAoChat: () => eventos.push("voltar"),
  },
  pintarMudancas: () => {
    const tela = porId.get("pendencias-tela");
    eventos.push("realce:" + (tela && tela.children.length ? "depois" : "antes"));
  },
};
globalThis.window = { confirm: () => false, Aya };
globalThis.location = { hash: "#pendencias", pathname: "/", search: "" };

import { pathToFileURL } from "node:url";
const mod = await import(pathToFileURL(process.argv[2]).href);
console.log("1. exporta:", Object.keys(mod).sort().join(","));

try {
  mod.montar();
  await mod.render();
  await new Promise((r) => setTimeout(r, 30));
  console.log("2. rotas:", rotas.join(", "));
  const tela = porId.get("pendencias-tela");
  console.log("3. tela desenhada:", Boolean(tela && tela.children.length));
  console.log("4. resumo:", JSON.stringify(porId.get("pendencias-resumo").textContent));
  const card = porId.get("pendencias-card");
  console.log("5. card desenhado:", Boolean(card && card.children.length),
              "| hidden:", card && card.hidden);
  console.log("6. rotulo do motor:", JSON.stringify(card && card.titulo),
              "| resumo do card:", JSON.stringify(card && card.resumo));
  console.log("7. realce depois do redesenho:",
              eventos.filter((e) => e.startsWith("realce:")).join(","));

  const leituras = rotas.filter((r) => r === "/pendencias").length;
  await Promise.all([mod.card(), mod.evento.backlog({ id: 1, project: "aya" })]);
  await new Promise((r) => setTimeout(r, 30));
  const depois = rotas.filter((r) => r === "/pendencias").length;
  console.log("8. SSE + card recarregaram:", depois - leituras, "leitura(s) (uma so)");
  // Card estreito nao abre o formulario de projeto: o botao so' existe na tela
  // cheia (#pendencias). No aside de 320px os campos nao cabiam.
  const corpoDoCard = card.children[1] || new NoFalso("div");
  const textoDoCard = JSON.stringify(corpoDoCard.children.map((no) => no.className));
  console.log("10. card sem form de projeto:", !textoDoCard.includes("projeto-novo"));
  const telaNo = porId.get("pendencias-tela");
  const classesDaTela = JSON.stringify((telaNo.children[0] || { children: [] })
    .children.map((no) => no.className || ""));
  console.log("11. tela ainda tem projeto-acoes:", classesDaTela.includes("projeto-acoes"));
  // O seletor do item e' de nivel de raciocinio (nao o esforco antigo).
  console.log("12. seletor de nivel:", mod.estilo.includes("select.nivel-sel"),
              "| sem esforco:", !mod.estilo.includes("esforco"));
} catch (erro) {
  erros.push(erro);
  console.log("ERRO:", erro.message);
}
console.log("9. estilo injetavel:", mod.estilo.includes(".pendencias-card"),
            "| botao ausente:", mod.botao === undefined);
if (erros.length) process.exit(1);
