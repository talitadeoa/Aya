"""Fachada sincrona do backlog: os `.md` de cada projeto viram a lista.

O ARQUIVO e a fonte de verdade (`aya/pendencias/markdown.py`), nao o
banco: o banco guarda o estado do despacho (pending -> queued -> running -> pr)
e o texto que veio do arquivo. Ler e escrever no `.md` e a unica forma de mudar
a lista — e por isso o sync e offline (nada de rede) e o `/backlog add`
escreve no arquivo tambem.

`BacklogFacade` esconde duas diferencas de ambiente:

* ``sync()`` e sincrono (ferramentas do agente e rotas HTTP) e ``sync_async``
  existe para quem ja esta no loop do motor;
* ``run()`` so marca o item como ``queued`` e avisa o worker (``kick``). Quem
  executa o pi e o worker, nunca a ferramenta.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from aya.config import normalizar_thinking
from aya.pendencias import markdown
from aya.pendencias.config import PendingConfig
from aya.pendencias.projects import Projeto, do_projeto, para_mapa
from aya.pendencias.repos import validate_repo
from aya.pendencias.service import (
    STATUSES,
    BacklogService,
    BacklogUnavailable,
    fingerprint,
)

logger = logging.getLogger("aya.pendencias")

# Rotulos de status que a tela mostra (o JSON leva o codigo e o rotulo).
STATUS_LABELS = {
    "pending": "Pendente",
    "queued": "Enviado ao Mini PC",
    "running": "Em execucao no Pi",
    "pr": "PR aberto",
    "done": "Concluido",
    "failed": "Erro",
}


class BacklogFacade:
    """Operacoes do backlog sem depender do loop do motor."""

    def __init__(
        self,
        cfg: PendingConfig,
        store: Any,
        *,
        kick: Callable[[], None] | None = None,
        on_set_repo: Callable[[str, str], dict[str, Any]] | None = None,
        on_save_project: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
        on_remove_project: Callable[[str], dict[str, Any]] | None = None,
        on_set_item: Callable[[int, dict[str, Any]], dict[str, Any]] | None = None,
        base: Any = None,
    ) -> None:
        self.cfg = cfg
        self.store = store
        self._kick = kick
        # Diretorio contra o qual fontes relativas resolvem (o diretorio de
        # trabalho do motor; ``None`` = diretorio atual).
        self.base = base
        # Quem grava o repo e o mixin (o TOML mora no Control Center); aqui so
        # fica o gancho, para o backlog nao importar `aya.control`.
        self._on_set_repo = on_set_repo
        # Mesmo pacto para o registro de projetos (`[[backlog.projetos]]`) e
        # para as edicoes do item (tamanho, concluir, apagar).
        self._on_save_project = on_save_project
        # Apagar projeto: o `.md` e o registro saem juntos (o `on_remove_project`
        # reescreve `[[pendencias.projetos]]`).
        self._on_remove_project = on_remove_project
        self._on_set_item = on_set_item
        # Cache por chamada: ler o `.md` de cada projeto uma vez por snapshot
        # (e nao um por grupo) evita varrer a pasta duas vezes.
        self._descricoes: dict[str, str] = {}

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.enabled)

    def service(self) -> BacklogService:
        return BacklogService(self.store, self.cfg.prune_days)

    def set_kick(self, kick: Callable[[], None] | None) -> None:
        """Liga a fachada ao worker (o mixin chama isto ao subir a fila)."""
        self._kick = kick

    # ------------------------------------------------------------------ leitura
    def snapshot(self) -> dict[str, Any]:
        try:
            service = self.service()
            grupos = service.pages()
            contadores = service.counts()
        except BacklogUnavailable as exc:
            return {
                "enabled": self.enabled,
                "reason": str(exc),
                "groups": [],
                "items": [],
                "counts": {},
                "labels": STATUS_LABELS,
            }
        for grupo in grupos:
            projeto = do_projeto(self.cfg, str(grupo.get("project") or ""))
            dados = projeto.to_dict() if projeto is not None else {}
            self._completar_grupo(grupo, dados)
        # Projeto do registro que ainda nao tem item nenhum entra vazio: criar
        # um projeto pelo chat/zap/card tem de aparecer no card **na hora**, e
        # nao so' no seletor de "novo item". O `.js` ja' desenha o grupo sem
        # itens ("nenhum item neste projeto").
        grupos.extend(self._grupos_vazios(grupos))
        return {
            "enabled": self.enabled,
            "reason": "" if self.enabled else "backlog desligado (backlog.enabled = false)",
            "groups": grupos,
            "items": [
                dict(item, status_label=STATUS_LABELS.get(str(item.get("status")), ""))
                for grupo in grupos
                for item in grupo["items"]
            ],
            "counts": contadores,
            "labels": STATUS_LABELS,
            "repos": dict(self.cfg.repos),
            "projetos": para_mapa(self.cfg),
            "executores": {
                "pr": "abre PR no GitHub",
                "pasta": "o pi trabalha na pasta e entrega um arquivo",
                "manual": "nao roda nada: o item e fechado a mao",
            },
            "prune_days": self.cfg.prune_days,
            "fontes": list(self.cfg.fontes),
            "as_of": datetime.now().astimezone().isoformat(timespec="seconds"),
        }

    def list_items(self, include_concluded: bool = True) -> list[dict[str, Any]]:
        try:
            return self.service().list_items(include_concluded=include_concluded)
        except BacklogUnavailable:
            return []

    def _completar_grupo(
        self, grupo: dict[str, Any], dados: dict[str, Any]
    ) -> dict[str, Any]:
        """Campos que a tela usa para decidir o que fazer com o projeto.

        Um lugar so' para os grupos com item e para os vazios (projeto recem-
        criado): sem isso o grupo vazio nasceria sem `executor`/`repo` e o
        cabecalho mentiria "falta configurar".
        """
        nome = str(grupo.get("project") or "")
        # O grupo leva o que a tela precisa decidir sem reimplementar regra:
        # executor, repo, pasta, tipo e se falta algo para despachar.
        grupo["repo"] = str(dados.get("repo") or self.cfg.repo_for(nome))
        # Executor declarado do projeto; sem registro, o default continua
        # sendo `pr` (o comportamento antigo: repo -> clone -> PR). Projeto
        # nao-codigo declara `pasta`/`manual` no registro.
        grupo["executor"] = str(dados.get("executor") or grupo.get("executor") or "pr")
        grupo["tipo"] = str(dados.get("tipo") or "")
        grupo["pasta"] = str(dados.get("pasta") or "")
        grupo["artefatos"] = str(dados.get("artefatos") or "")
        grupo["descricao"] = self._descricao_do_projeto(nome)
        # Projeto sem o que o executor precisa: a tela mostra "falta" e o
        # item nao despacha ate alguem preencher.
        grupo["needs_repo"] = _precisa_repo(grupo)
        grupo["needs_pasta"] = _precisa_pasta(grupo)
        grupo["needs_setup"] = bool(grupo["needs_repo"] or grupo["needs_pasta"])
        for item in grupo.get("items") or []:
            item["status_label"] = STATUS_LABELS.get(str(item.get("status")), "")
            if not item.get("executor"):
                item["executor"] = grupo["executor"]
        return grupo

    def _grupos_vazios(self, grupos: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Um projeto do registro sem item nenhum vira grupo vazio.

        A colecao nasce vazia e o primeiro projeto e' criado pela pessoa: sem
        este grupo o card nao muda quando ela cria o projeto (parece que nao
        criou nada). O `.js` ja' desenha o grupo sem itens ("nenhum item neste
        projeto") e o `<details>` fica fechado (`open=False`).

        Mora em `projetos`, e nao em `repos`: o mapa antigo
        (``[pendencias.repos]``) so' diz onde o repo mora, nao que a pessoa
        criou um projeto -- ele nao pode encher o card de grupo vazio.
        """
        existentes = {str(g.get("project") or "").strip().lower() for g in grupos}
        vazios: list[dict[str, Any]] = []
        for projeto in self.cfg.projetos:
            nome = " ".join(str(projeto.nome or "").split())
            chave = nome.lower()
            if not nome or chave in existentes:
                continue
            grupo: dict[str, Any] = {
                "project": nome,
                "title": nome,
                "page_id": "",
                "items": [],
                "counts": dict.fromkeys(STATUSES, 0),
                "open": False,
                "executor": str(projeto.executor or ""),
            }
            vazios.append(self._completar_grupo(grupo, projeto.model_dump()))
        return vazios

    # ------------------------------------------------------------------ extras
    def _descricao_do_projeto(self, projeto: str) -> str:
        """Paragrafo do `.md` do projeto ("o que e"), para a tela e o prompt."""
        chave = str(projeto or "").strip().lower()
        if not chave:
            return ""
        if chave in self._descricoes:
            return self._descricoes[chave]
        descricao = ""
        try:
            caminho = markdown.arquivo_do_projeto(
                list(self.cfg.fontes), projeto, base=self.base
            )
            if caminho is not None:
                descricao = markdown.interpretar(caminho).descricao
        except OSError:
            descricao = ""
        self._descricoes[chave] = descricao
        return descricao

    # ---------------------------------------------------------- sincronizacao
    def sync(self) -> dict[str, Any]:
        """Le os `.md` das fontes e grava os itens. Retorna os contadores.

        Offline por construcao: o arquivo e a fonte, entao um "atualizar" na
        tela nunca depende de rede. Versao sincrona para as ferramentas e as
        rotas HTTP; ``sync_async`` existe para quem ja esta no loop do motor.
        """
        return self._ler_fontes()

    async def sync_async(self) -> dict[str, Any]:
        return self._ler_fontes()

    def _ler_fontes(self) -> dict[str, Any]:
        """Sincroniza arquivos com o banco: gravar, mover (rename) e purgar.

        Tres fases, nesta ordem, e a ultima depende das duas primeiras:

        1. **gravar** - cada arquivo entra com seus itens (o ``page_id`` e o
           caminho do arquivo, estavel);
        2. **reconciliar** - grupo sem arquivo correspondente foi renomeado
           (o titulo mudou mas o caminho e o mesmo, ou quase os mesmos textos)
           -> move;
        3. **purgar** - o arquivo sumiu de todas as fontes -> apaga.

        ``purge`` e o padrao (o arquivo e a fonte: apagar o `.md` apaga o
        grupo). Arquivo ilegivel nunca apaga nada: o erro sobe antes da purga.
        """
        if not self.enabled:
            raise RuntimeError("backlog desligado (backlog.enabled = false)")
        documentos = markdown.ler_fontes(list(self.cfg.fontes), base=self.base)
        service = self.service()
        encontrados = inseridos = atualizados = removidos = total = 0
        atuais: dict[str, dict[str, Any]] = {}
        lidos: list[tuple[str, str, str, list[tuple[str, bool]], bool]] = []
        # Nivel de raciocinio e `[id:N]` andam junto com o item: o primeiro vem
        # da tag do `.md`, o segundo e o vinculo com a linha do banco (escrito
        # no item novo, usado para achar a linha no re-sync).
        meta: dict[str, tuple[list[str], list[int]]] = {}
        for documento in documentos:
            itens = documento.itens
            truncado = len(itens) > int(self.cfg.max_items)
            if truncado:
                itens = itens[: int(self.cfg.max_items)]
            lidos.append(
                (documento.page_id, documento.projeto, documento.titulo, itens, truncado)
            )
            meta[documento.page_id] = (
                documento.tamanhos[: len(itens)],
                documento.ids[: len(itens)],
            )
            atuais[documento.projeto] = {
                "page_id": documento.page_id,
                "fingerprints": {fingerprint(texto) for texto, _ in itens},
            }

        movidos = purgados = 0
        self._descricoes.clear()
        orfaos = service.known_projects() - set(atuais)
        if orfaos:
            movidos, purgados, absorvidos = self._reconciliar(service, orfaos, atuais)
            for projeto in absorvidos:
                # O grupo absorvido nao volta na lista de "atuais": ele deixou
                # de existir (os itens agora sao do novo).
                atuais.pop(projeto, None)

        for page_id, projeto, titulo, itens, truncado in lidos:
            tamanhos, ids = meta.get(page_id, ([], []))
            resultado = service.sync_page(
                page_id=page_id,
                project=projeto,
                title=titulo,
                items=itens,
                # Arquivo cortado em `max_items`: o que falta e corte, nao
                # linha apagada -- nao pode sumir do card.
                prune=not truncado,
            )
            self._aplicar_meta(service, projeto, page_id, itens, tamanhos, ids)
            encontrados += 1
            inseridos += int(resultado["inserted"])
            atualizados += int(resultado["updated"])
            removidos += int(resultado.get("removed") or 0)
            total += int(resultado["total"])
        logger.info(
            "backlog: %d arquivo(s), %d item(ns) novos, %d atualizados, "
            "%d removidos, %d movidos, %d purgado(s)",
            encontrados,
            inseridos,
            atualizados,
            removidos,
            movidos,
            purgados,
        )
        return {
            "ok": True,
            "pages": encontrados,
            "inserted": inseridos,
            "updated": atualizados,
            "removed": removidos,
            "moved": movidos,
            "purged": purgados,
            "items": total,
            "fontes": list(self.cfg.fontes),
        }

    def _aplicar_meta(
        self,
        service: BacklogService,
        projeto: str,
        page_id: str,
        itens: list[tuple[str, bool]],
        tamanhos: list[str],
        ids: list[int],
    ) -> None:
        """Grava o tamanho de cada item e o `[id:N]` que falta no arquivo.

        O texto de ``[id:N]`` e do arquivo: o banco nunca reescreve a linha a
        nao ser para **acrescentar** o id de um item que ja existe. Assim a
        lista continua da pessoa e o vinculo sobrevive a re-sync.
        """
        if not itens:
            return
        linhas = service.list_items(page_id=page_id, include_concluded=True)
        if not linhas:
            linhas = service.list_items(project=projeto, include_concluded=True)
        por_marca = {
            str(item.get("fingerprint") or ""): item for item in linhas
        }
        caminho = markdown.arquivo_do_projeto(
            list(self.cfg.fontes), projeto, base=self.base
        )
        for indice, (texto, _concluido) in enumerate(itens):
            item = por_marca.get(fingerprint(texto))
            if item is None:
                continue
            tamanho = tamanhos[indice] if indice < len(tamanhos) else ""
            item_id = int(item.get("id") or 0)
            # O `.md` e a fonte tambem do nivel: tag que sumiu da linha limpa o
            # nivel no banco (vazio e' um valor, ver `gravar_tamanho`).
            if str(item.get("size") or "") != tamanho:
                service.set_size(item_id, tamanho)
            tem_id = indice < len(ids) and bool(ids[indice])
            if caminho is not None and item_id and not tem_id:
                # A marca entra no fim da linha, sem tocar no resto.
                markdown.gravar_id(caminho, item_id, texto=texto)

    def _reconciliar(
        self,
        service: BacklogService,
        orfaos: set[str],
        atuais: dict[str, dict[str, Any]],
    ) -> tuple[int, int, set[str]]:
        """Decide, para cada grupo sem arquivo, entre mover e apagar.

        Devolve ``(movidos, purgados, projetos_absorvidos)``. Renome de
        arquivo e reconhecido por dois sinais, nesta ordem:

        1. o ``page_id`` (caminho do arquivo) aparece agora num grupo novo --
           mudou o titulo `# ...` e o caminho continuou o mesmo;
        2. o grupo novo tem praticamente os mesmos textos (>= 80%) -- o
           arquivo foi renomeado/movido.

        Sem sinal nenhum, o arquivo saiu das fontes e o grupo e apagado. O
        PR ja aberto continua no GitHub; o card e dos arquivos.
        """
        movidos = purgados = 0
        absorvidos: set[str] = set()
        for antigo in sorted(orfaos):
            atual = self._arquivo_atual_de(service, antigo, atuais)
            if atual:
                quantos = service.move_project(antigo, atual)
                if quantos:
                    movidos += 1
                    absorvidos.add(antigo)
                    logger.info(
                        "backlog: arquivo renomeado, %s -> %s (%d itens)",
                        antigo,
                        atual,
                        quantos,
                    )
                continue
            quantos = service.purge_project(antigo)
            if quantos:
                purgados += 1
                logger.info(
                    "backlog: '%s' saiu das fontes, %d item(ns) apagados",
                    antigo,
                    quantos,
                )
        return movidos, purgados, absorvidos

    def _arquivo_atual_de(
        self,
        service: BacklogService,
        antigo: str,
        atuais: dict[str, dict[str, Any]],
    ) -> str:
        """Grupo novo que corresponde ao arquivo renomeado (``""`` se nenhum)."""
        caminhos: set[str] = set()
        for item in service.list_items(project=antigo, include_concluded=True, limit=2000):
            page_id = str(item.get("page_id") or "")
            if page_id:
                caminhos.add(page_id)
        for novo, dados in atuais.items():
            if novo != antigo and str(dados.get("page_id") or "") in caminhos:
                return novo
        meus = service.fingerprints_of(antigo)
        if not meus:
            return ""
        melhor, melhor_taxa = "", 0.0
        for novo, dados in atuais.items():
            dele = set(dados.get("fingerprints") or set())
            if not dele:
                continue
            taxa = len(meus & dele) / len(meus | dele)
            if taxa >= 0.8 and taxa > melhor_taxa:
                melhor, melhor_taxa = novo, taxa
        return melhor


    # ----------------------------------------------------------------- escrita
    def add(
        self,
        text: str,
        project: str = "",
        *,
        size: str = "",
        executor: str = "",
        descricao: str = "",
    ) -> dict[str, Any]:
        """Item novo: grava no `.md` do projeto **e** no banco.

        O arquivo e a fonte, entao a escrita comeca por ele: se o `.md` nao
        aceitar (pasta sem permissao, nome invalido), nada e gravado no banco
        e o erro chega a quem pediu. Sem projeto, o item vai para o grupo
        ``chat`` (nao ha arquivo para um item avulso).
        """
        if not self.enabled:
            raise RuntimeError("backlog desligado (backlog.enabled = false)")
        titulo = " ".join(str(text or "").split())
        if not titulo:
            raise ValueError("item vazio")
        nome = " ".join(str(project or "").split())
        # Nivel de raciocinio do item: o vocabulario de `agent.thinking`. Tag
        # que o motor nao conhece (`.md` antigo) nao vira nivel -- some, em vez
        # de viajar como ``--thinking chato`` para o pi.
        tamanho = normalizar_thinking(str(size or ""))
        # Executor do item: o do projeto declarado; sem projeto, o que a pessoa
        # escolheu (senao vazio -- o job resolve no despacho).
        projeto_cfg = do_projeto(self.cfg, nome)
        execucao = (
            projeto_cfg.executor
            if projeto_cfg is not None
            else str(executor or "").strip().lower()
        )
        # 1. banco: e o id que a linha do `.md` vai carregar (`[id:N]`). Sem
        #    ele, reescrever o texto de um item perderia o status do PR.
        item = self.service().add_chat_item(
            titulo, project=nome, size=tamanho, executor=execucao
        )
        # 2. arquivo: o `.md` e a fonte e recebe a linha com nivel e id.
        if nome:
            try:
                caminho = self._gravar_no_arquivo(
                    titulo,
                    nome,
                    tamanho=tamanho,
                    item_id=int(item.get("id") or 0),
                    descricao=descricao if projeto_cfg is None else "",
                    tipo=(projeto_cfg.tipo if projeto_cfg is not None else ""),
                )
            except (OSError, RuntimeError) as exc:
                # Arquivo sem permissao nao pode deixar o banco mentindo: o
                # item sai e o erro sobe para quem pediu.
                self.service().delete(int(item.get("id") or 0))
                raise RuntimeError(f"backlog: nao foi possivel escrever no .md: {exc}") from exc
            _ = caminho
        return self.service().get(int(item.get("id") or 0)) or item

    def _gravar_no_arquivo(
        self,
        texto: str,
        projeto: str,
        *,
        tamanho: str = "",
        item_id: int = 0,
        descricao: str = "",
        tipo: str = "",
    ) -> Path:
        """Acrescenta o item no `.md` do projeto, criando-o se preciso."""
        caminho = markdown.arquivo_do_projeto(
            list(self.cfg.fontes), projeto, base=self.base
        )
        if caminho is None:
            pasta = markdown.pasta_de_escrita(list(self.cfg.fontes), base=self.base)
            if pasta is None:
                raise RuntimeError(
                    "backlog: nenhuma pasta de fontes configurada para escrever "
                    "(backlog.fontes)"
                )
            caminho = markdown.criar_arquivo(
                pasta, projeto, descricao=descricao, tipo=tipo
            )
        markdown.append_item(
            caminho,
            texto,
            projeto=projeto,
            tamanho=tamanho,
            item_id=item_id,
        )
        return caminho

    def run(self, item_id: int) -> dict[str, Any]:
        """Enfileira o item (quem executa e o worker do motor)."""
        if not self.enabled:
            raise RuntimeError("backlog desligado (backlog.enabled = false)")
        item = self.service().mark_queued(int(item_id))
        if self._kick is not None:
            try:
                self._kick()
            except Exception as exc:  # motor sem loop: o polling pega
                logger.debug("backlog: kick falhou: %s", exc)
        return item

    def set_repo(self, project: str, repo: str) -> dict[str, Any]:
        """Grava ``backlog.repos.<projeto>`` no TOML (backup) e reflete aqui.

        O contrato do repo (``dono/nome``) é validado pelo ``validate_repo``;
        quem grava é o gancho do mixin, que fala com o ``ControlCenter``.
        """
        nome = " ".join(str(project or "").split())
        if not nome:
            raise ValueError("projeto vazio")
        dono_repo = validate_repo(repo)
        if self._on_set_repo is None:
            raise RuntimeError("motor sem config gravavel: repositorio nao salvo")
        resultado = self._on_set_repo(nome, dono_repo)
        self.cfg.repos[nome] = dono_repo
        return {**resultado, "project": nome, "repo": dono_repo}

    def arquivo_do_projeto(self, projeto: str) -> Path | None:
        """O `.md` deste projeto (``None`` = ainda nao existe)."""
        return markdown.arquivo_do_projeto(
            list(self.cfg.fontes), projeto, base=self.base
        )

    def salvar_projeto(self, projeto: dict[str, Any]) -> dict[str, Any]:
        """Cria/atualiza um projeto do registro e garante o `.md` dele.

        Duas coisas acontecem aqui, e as duas sao necessarias para o projeto
        existir de verdade: a entrada no TOML (``[[backlog.projetos]]``) e o
        arquivo ``<projeto>.md`` com a descricao (a lista mora nele). O
        ``.md`` vem **antes** do TOML: se a pasta nao aceitar escrita, nada e
        gravado na configuracao.
        """
        if not self.enabled:
            raise RuntimeError("backlog desligado (backlog.enabled = false)")
        dados = dict(projeto or {})
        nome = " ".join(str(dados.get("nome") or dados.get("name") or "").split())
        if not nome:
            raise ValueError("projeto vazio (informe o nome)")
        # Valida pelo normalizador antes de tocar em arquivo: executor sem
        # repo/pasta e recusado com a mensagem certa (nao vira erro de git).
        normalizado = _normalizar_projeto(dados)
        caminho = self.arquivo_do_projeto(nome)
        if caminho is None:
            pasta = markdown.pasta_de_escrita(list(self.cfg.fontes), base=self.base)
            if pasta is None:
                raise RuntimeError(
                    "backlog: nenhuma pasta de fontes configurada para escrever "
                    "(backlog.fontes)"
                )
            caminho = markdown.criar_arquivo(
                pasta,
                nome,
                descricao=str(dados.get("descricao") or ""),
                tipo=normalizado.tipo,
            )
        elif str(dados.get("descricao") or "").strip():
            # Projeto que ja existe: a descricao vai para o topo do `.md` (e o
            # que alimenta o prompt e o resumo da tela).
            markdown.gravar_descricao(caminho, str(dados.get("descricao") or ""))
        if self._on_save_project is None:
            raise RuntimeError("motor sem config gravavel: projeto nao salvo")
        resultado = self._on_save_project(nome, dados)
        self._descricoes.clear()
        return {**resultado, "project": nome, "path": str(caminho)}

    def renomear_projeto(self, projeto: str, novo: str) -> dict[str, Any]:
        """Renomeia o projeto: `.md` (nome e titulo), itens e registro.

        A ordem e' a que nao perde dado: o arquivo muda primeiro (sem ele o
        projeto nao existe), depois os itens trocam de grupo no banco (sem isso
        o sync os veria como "sumidos" no arquivo novo e recriaria), e o
        registro em memoria por ultimo.
        """
        if not self.enabled:
            raise RuntimeError("backlog desligado (backlog.enabled = false)")
        nome = " ".join(str(projeto or "").split())
        alvo = " ".join(str(novo or "").split())
        if not nome or not alvo:
            raise ValueError("informe o projeto e o novo nome")
        if nome.lower() == alvo.lower():
            raise ValueError("o nome novo e' igual ao atual")
        if do_projeto(self.cfg, alvo) is not None:
            raise ValueError(f"ja' existe um projeto chamado {alvo}")
        caminho = self.arquivo_do_projeto(nome)
        movido = ""
        if caminho is not None:
            destino = caminho.with_name(f"{markdown._slug(alvo)}.md")
            if destino != caminho:
                if destino.exists():
                    raise ValueError(
                        f"ja' existe o arquivo {destino.name}; apague ou renomeie antes"
                    )
                caminho.replace(destino)
                movido = str(destino)
            # O titulo `# ...` vence o nome do arquivo: sem trocar, o grupo
            # continuaria com o nome antigo.
            markdown.gravar_titulo(destino if destino.exists() else caminho, alvo)
        self.service().move_project(nome, alvo)
        if self._on_save_project is not None:
            # Reescreve o registro com o nome novo (o `on_save_project` do
            # motor valida e guarda; o TOML e' gravado pelo chamador).
            dados = do_projeto(self.cfg, nome)
            payload = dados.to_dict() if dados is not None else {}
            payload.pop("nome", None)
            payload.pop("project", None)
            self._on_save_project(alvo, payload)
        if self._on_remove_project is not None:
            self._on_remove_project(nome)
        self._descricoes.clear()
        return {
            "ok": True,
            "project": alvo,
            "from": nome,
            "items": self.service().counts().get("total", 0),
            "path": movido,
        }

    def remover_projeto(self, projeto: str, *, trash: Path | None = None) -> dict[str, Any]:
        """Apaga o projeto: itens do banco, `.md` (para o ``trash``) e registro.

        Tres coisas, na ordem que nao deixa o card mentindo:

        1. os itens do grupo saem do banco (``purge_project`` apaga so'
           ``source='agenda'``; o item de chat do projeto vai junto por nome);
        2. o `.md` **sai das fontes** -- com ``trash`` ele e' movido, senao a
           proxima sincronizacao o traria de volta como projeto vivo;
        3. o registro em ``[[pendencias.projetos]]`` e' reescrito sem ele.

        Projeto desconhecido (nem no banco, nem arquivo, nem registro) e'
        ``KeyError``: apagar o que nao existe tem de ser erro visivel, nao um
        "ok" silencioso.
        """
        if not self.enabled:
            raise RuntimeError("backlog desligado (backlog.enabled = false)")
        nome = " ".join(str(projeto or "").split())
        if not nome:
            raise ValueError("projeto vazio (informe o nome)")
        caminho = self.arquivo_do_projeto(nome)
        service = self.service()
        # Itens do grupo: os de arquivo (fonte) e os criados pelo chat com o
        # mesmo nome de projeto. Sem os dois, o grupo continuaria no card.
        com_itens = service.purge_project(nome) + service.delete_project_items(nome)
        registrado = self._on_remove_project is not None and do_projeto(
            self.cfg, nome
        ) is not None
        if caminho is None and not com_itens and not registrado:
            raise KeyError(nome)
        movido = ""
        if caminho is not None:
            destino = None
            if trash is not None:
                carimbo = datetime.now().strftime("%Y%m%d-%H%M%S")
                destino = Path(trash) / carimbo / caminho.name
            markdown.remover_arquivo(caminho, backup=destino)
            movido = str(destino or caminho)
        if self._on_remove_project is not None:
            self._on_remove_project(nome)
        self._descricoes.clear()
        return {
            "ok": True,
            "project": nome,
            "items": com_itens,
            "path": movido,
            "trash": str(trash) if trash is not None and movido else "",
        }

    def set_item(self, item_id: int, campos: dict[str, Any]) -> dict[str, Any]:
        """Edita um item (nivel de raciocinio/executor) no banco e no `.md`.

        O `.md` e a fonte, mas o item pode ter nascido no chat (sem arquivo) --
        nesse caso so o banco muda. O nivel no arquivo vale para o proximo sync
        (a tag `[medio]` e lida de lá).
        """
        if not self.enabled:
            raise RuntimeError("backlog desligado (backlog.enabled = false)")
        item = self.service().get(int(item_id))
        if item is None:
            raise KeyError(item_id)
        service = self.service()
        # ``size`` vazio e' um valor de verdade ("nivel do motor"): limpa o que
        # estava no `.md` e no banco em vez de ser ignorado como antes.
        if "size" in campos:
            tamanho = normalizar_thinking(str(campos.get("size") or ""))
            service.set_size(int(item_id), tamanho)
            self._gravar_tamanho(item, tamanho)
        executor = str(campos.get("executor") or "").strip().lower()
        if executor in {"pr", "pasta", "manual"}:
            service.set_executor(int(item_id), executor)
        atual = service.get(int(item_id)) or item
        return {
            **atual,
            "status_label": STATUS_LABELS.get(str(atual.get("status")), ""),
        }

    def _gravar_tamanho(self, item: dict[str, Any], tamanho: str) -> None:
        caminho = self.arquivo_do_projeto(str(item.get("project") or ""))
        if caminho is None:
            return
        markdown.gravar_tamanho(
            caminho, int(item.get("id") or 0), tamanho, texto=str(item.get("title") or "")
        )

    def editar_texto(self, item_id: int, texto: str) -> dict[str, Any]:
        """Troca o texto do item (banco + linha do `.md`).

        O arquivo vem primeiro pela mesma razao do ``remover``: se o banco
        mudasse e o `.md` nao, o proximo sync desfaria a edicao (o arquivo e'
        a fonte).
        """
        if not self.enabled:
            raise RuntimeError("backlog desligado (backlog.enabled = false)")
        novo = " ".join(str(texto or "").split())
        if not novo:
            raise ValueError("texto vazio: diga o novo texto do item")
        service = self.service()
        item = service.get(int(item_id))
        if item is None:
            raise KeyError(item_id)
        caminho = self.arquivo_do_projeto(str(item.get("project") or ""))
        if caminho is not None and caminho.is_file():
            try:
                markdown.renomear_item(
                    caminho,
                    int(item_id),
                    novo,
                    antigo=str(item.get("title") or ""),
                )
            except OSError as exc:
                raise RuntimeError(
                    f"nao consegui editar o .md ({exc}); o item continua como estava"
                ) from exc
        service.set_title(int(item_id), novo)
        atual = service.get(int(item_id)) or item
        return {
            **atual,
            "status_label": STATUS_LABELS.get(str(atual.get("status")), ""),
        }

    def mover(self, item_id: int, projeto: str, *, escopo: str = "") -> dict[str, Any]:
        """Muda o item de projeto (banco + linha do `.md` de destino).

        Sai do arquivo antigo e entra no novo com o **mesmo** ``[id:N]``, entao
        o estado de despacho (fila, PR) acompanha. Projeto vazio = item solto
        do grupo ``chat``.

        ``escopo`` nada faz aqui (o id ja' identifica o item): existe para o
        contrato ser o mesmo do servico, que usa o escopo para achar o item
        pelo texto (``"move a tarefa X do projeto A para o projeto B"``).
        """
        if not self.enabled:
            raise RuntimeError("backlog desligado (backlog.enabled = false)")
        nome = " ".join(str(projeto or "").split())
        service = self.service()
        item = service.get(int(item_id))
        if item is None:
            raise KeyError(item_id)
        if nome and do_projeto(self.cfg, nome) is None:
            conhecidos = sorted(para_mapa(self.cfg)) or ["(nenhum)"]
            raise ValueError(
                f"projeto desconhecido: {nome} (existem: {', '.join(conhecidos)})"
            )
        atual = str(item.get("project") or "")
        if atual == nome:
            return item
        # 1. tira do `.md` antigo (se houver arquivo para ele).
        if atual:
            antigo = self.arquivo_do_projeto(atual)
            if antigo is not None and antigo.is_file():
                try:
                    markdown.remover_item(antigo, int(item_id))
                except OSError as exc:
                    raise RuntimeError(f"nao consegui tirar do .md antigo: {exc}") from exc
        # 2. entra no `.md` do destino, criando o arquivo se preciso.
        if nome:
            destino = do_projeto(self.cfg, nome)
            try:
                self._gravar_no_arquivo(
                    str(item.get("title") or ""),
                    nome,
                    tamanho=str(item.get("size") or ""),
                    item_id=int(item_id),
                    tipo=(destino.tipo if destino is not None else ""),
                )
            except (OSError, RuntimeError) as exc:
                raise RuntimeError(f"nao consegui escrever no .md do destino: {exc}") from exc
        service.set_project(int(item_id), nome)
        atualizado = service.get(int(item_id)) or item
        return {
            **atualizado,
            "status_label": STATUS_LABELS.get(str(atualizado.get("status")), ""),
        }

    def concluir(self, item_id: int) -> dict[str, Any]:
        """Marca o item como concluido (e fecha a linha do `.md`).

        E o caminho do projeto ``manual``: o trabalho aconteceu fora da Aya e a
        pessoa so diz que acabou. Tambem serve para "dar por bom" um item que
        vai ficar pendente exponencialmente.
        """
        if not self.enabled:
            raise RuntimeError("backlog desligado (backlog.enabled = false)")
        service = self.service()
        item = service.get(int(item_id))
        if item is None:
            raise KeyError(item_id)
        service.mark_done(int(item_id))
        self._marcar_no_md(item)
        atual = service.get(int(item_id)) or item
        return {
            **atual,
            "status_label": STATUS_LABELS.get(str(atual.get("status")), ""),
        }

    def marcar_no_md(self, item: dict[str, Any]) -> bool:
        """Escreve ``- [x]`` na linha do item (usado pelo worker no sucesso)."""
        return self._marcar_no_md(item)

    def _marcar_no_md(self, item: dict[str, Any]) -> bool:
        caminho = self.arquivo_do_projeto(str(item.get("project") or ""))
        if caminho is None:
            return False
        try:
            return markdown.marcar_concluido(
                caminho,
                int(item.get("id") or 0),
                texto=str(item.get("title") or ""),
            )
        except OSError as exc:
            logger.warning("backlog: nao consegui marcar o .md: %s", exc)
            return False

    def remove(self, item_id: int) -> bool:
        """Apaga o item do banco e tambem a linha do `.md` (a fonte vence).

        **O arquivo vem primeiro.** Ao contrario: se o banco saisse antes e a
        escrita no `.md` falhasse, a linha continuaria la' e o proximo sync
        traria o item de volta com id novo -- o item "apagado" reaparecendo na
        tela. Falha de arquivo (sem permissao) aborta o delete do banco.
        """
        if not self.enabled:
            raise RuntimeError("backlog desligado (backlog.enabled = false)")
        service = self.service()
        item = service.get(int(item_id))
        if item is None:
            return False
        caminho = self.arquivo_do_projeto(str(item.get("project") or ""))
        if caminho is not None and caminho.is_file():
            try:
                markdown.remover_item(
                    caminho,
                    int(item_id),
                    texto=str(item.get("title") or ""),
                )
            except OSError as exc:
                logger.warning("backlog: nao consegui tirar a linha do .md: %s", exc)
                raise RuntimeError(
                    f"nao consegui apagar do .md ({exc}); o item continua na lista"
                ) from exc
        return service.delete(int(item_id))

    # Nome antigo, mantido porque o servico e as rotas chamavam `remover`
    # antes desta versao (o `remove` era o delete seco, sem o `.md`).
    removido = remove


def _normalizar_projeto(dados: dict[str, Any]) -> Projeto:
    from aya.pendencias.projects import normalizar

    return normalizar(
        str(dados.get("nome") or dados.get("name") or ""),
        tipo=str(dados.get("tipo") or ""),
        executor=str(dados.get("executor") or ""),
        repo=str(dados.get("repo") or ""),
        pasta=str(dados.get("pasta") or ""),
        artefatos=str(dados.get("artefatos") or ""),
        branch=str(dados.get("branch") or ""),
        entrega=str(dados.get("entrega") or ""),
    )


def _precisa_repo(grupo: dict[str, Any]) -> bool:
    return str(grupo.get("executor") or "") == "pr" and not str(grupo.get("repo") or "")


def _precisa_pasta(grupo: dict[str, Any]) -> bool:
    return str(grupo.get("executor") or "") == "pasta" and not str(
        grupo.get("pasta") or ""
    )


__all__ = ["STATUS_LABELS", "BacklogFacade"]
