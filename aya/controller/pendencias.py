"""Servico de pendencias do motor: o que o card e o chat chamam.

Antes isto era um mixin do perfil (`aya_personal/mixin_backlog.py`, 446 linhas)
composto no `Orchestrator` por MRO. Pendencia **nao** e' dominio de um perfil:
toda instalacao tem a colecao, vazia ate a pessoa criar o primeiro projeto.
Entao o corpo mora aqui, num servico que o motor instancia, e o perfil nao
participa.

O servico e' a borda entre o motor (config + banco + loop + TOML) e o pacote
`aya/pendencias/` (fachada, worker, despacho ao `pi`). A regra de negocio esta'
la'; aqui so' o ciclo de vida e os ganchos que tocam o motor.
"""

from __future__ import annotations

import logging
from typing import Any

from aya.pendencias.config import PendingConfig
from aya.pendencias.executor import PiExecutor
from aya.pendencias.facade import BacklogFacade as PendenciasFacade
from aya.pendencias.job import BacklogJob as PendenciasJob
from aya.pendencias.worker import BacklogWorker as PendenciasWorker

logger = logging.getLogger("aya.pendencias")


def config_do_motor(cfg: Any) -> PendingConfig:
    """`PendingConfig` a partir do `Config` do motor.

    Le' ``[pendencias]`` e cai em ``[backlog]`` (o nome anterior): um TOML
    escrito antes do rename continua valendo, sem migracao de arquivo. O que
    estiver nas duas vale o que veio depois (`[pendencias]` ganha campo por
    campo), e `extra=ignore` descarta o que o motor ainda nao conhece.
    """
    extras = getattr(cfg, "extras", {}) or {}
    dados: dict[str, Any] = {}
    if isinstance(extras, dict):
        antigo = extras.get("backlog")
        if isinstance(antigo, dict):
            dados.update(antigo)
        novo = extras.get("pendencias")
        if isinstance(novo, dict):
            dados.update(novo)
    return PendingConfig.model_validate(dados)


class PendenciasService:
    """Pendencias: config, banco, a fachada e a fila do `pi`."""

    def __init__(self, cfg: Any, store: Any, *, directory: Any = None) -> None:
        # `cfg` e' o `Config` do motor (o `PendingConfig` fica em `self.pending`).
        self.motor_cfg = cfg
        self.pending = config_do_motor(cfg)
        self.store = store
        self.directory = directory
        self._facade: PendenciasFacade | None = None
        self._worker: PendenciasWorker | None = None
        # Aviso de tela (`change_watch`): o servico nao conhece a UI. Quem liga
        # e' o dono do motor (o `Orchestrator` no boot); sem ele, silencio.
        self.watch: Any = None

    def set_watch(self, callback: Any) -> None:
        """Liga o aviso ``callback(tipo, dados)`` deste servico ao canal.

        Mesmo contrato da ferramenta (`AgentClient.set_canal`): `tipo` e' o
        canal que a tela escuta e o assunto vai no payload. Aqui o canal e'
        ``backlog`` (a tela de pendencias do perfil ja escuta esse nome).
        """
        self.watch = callback

    def _avisar(self, **dados: Any) -> None:
        """Uma mudanca aconteceu: a tela redesenha sem esperar o turno."""
        avisar = self.watch
        if not callable(avisar):
            return
        try:
            avisar("backlog", dict(dados))
        except Exception:  # aviso de tela nunca derruba a escrita
            logger.debug("pendencias: watch falhou", exc_info=True)

    # ------------------------------------------------------------- ciclo de vida
    @property
    def enabled(self) -> bool:
        return bool(self.pending.enabled)

    @property
    def worker(self) -> PendenciasWorker | None:
        return self._worker

    def facade(self) -> PendenciasFacade:
        if self._facade is None:
            self._facade = PendenciasFacade(
                self.pending,
                self.store,
                kick=(self._worker.kick if self._worker is not None else None),
                on_set_repo=self._gravar_repo,
                on_save_project=self._gravar_projeto,
                on_remove_project=self._apagar_projeto,
                base=self.directory,
            )
        return self._facade

    def _trash(self) -> Any:
        """Pasta onde o `.md` de um projeto apagado vai parar (recuperavel)."""
        from pathlib import Path

        dados = Path(getattr(self.motor_cfg, "data_dir", "") or "")
        if not str(dados).strip():
            try:
                dados = self.motor_cfg.resolved_data_dir()
            except Exception:
                return None
        return dados / "pendencias-trash"

    def start(self) -> Any:
        """Sobe o worker da fila (um item por vez, retomado apos restart)."""
        if not self.enabled:
            return None
        if not self.store.pendencias_ready():
            logger.warning("pendencias: banco sem a tabela pending_items")
            return None
        if self._worker is not None and self._worker.running:
            return self._worker
        self._worker = PendenciasWorker(
            self.facade().service(),
            self._novo_job,
            notify=None,
            enabled=True,
            on_change=self._mudou,
            mark_file=self._marcar_no_md,
        )
        # O worker ignora o pedido quando nao ha loop rodando (CLI de turno
        # unico, teste): `start()` e' idempotente e o `kick` do card liga ele
        # de dentro do loop.
        self._worker.start()
        return self._worker

    def stop(self) -> None:
        """Para o worker. ``stop()`` do worker e' async; aqui e' o pedido."""
        if self._worker is not None:
            self._worker.enabled = False

    # ---------------------------------------------------------------- ganchos
    def _novo_job(self, item: dict[str, Any]) -> PendenciasJob:
        return PendenciasJob(self.pending, self.pi_config(), executor=self.executor())

    def pi_config(self) -> Any:
        """`PiConfig` do motor (o `[pi]` do TOML). Sem ele, `pr` recusa."""
        return getattr(self.motor_cfg, "pi", None)

    def executor(self) -> PiExecutor | None:
        """Harness do despacho, ou ``None`` (o item continua listavel/editavel).

        O ``pi`` e' o unico executor que o motor instala hoje. Sem
        ``[pi] enabled``, o card e o chat funcionam; so' o despacho falha com
        a mensagem de acao (``SEM_EXECUTOR``).
        """
        pi_cfg = self.pi_config()
        if pi_cfg is None or not getattr(pi_cfg, "enabled", False):
            return None
        return PiExecutor(pi_cfg)

    def _marcar_no_md(self, item: dict[str, Any]) -> bool:
        """Gancho do worker: fecha a linha do `.md` quando o item entrega."""
        try:
            return self.facade().marcar_no_md(item)
        except Exception as exc:  # arquivo e' acessorio: nunca derruba a fila
            logger.debug("pendencias: marcar no .md falhou: %s", exc)
            return False

    def _mudou(self, item: dict[str, Any]) -> None:
        """Aviso de tela (o card redesenha sem esperar o turno)."""
        logger.debug("pendencias: item mudou: %s", item.get("id"))
        self._avisar(
            event="changed",
            id=str(item.get("id") or ""),
            project=str(item.get("project") or ""),
            status=str(item.get("status") or ""),
            ok=True,
        )

    def _gravar_repo(self, projeto: str, repo: str) -> dict[str, Any]:
        """`[pendencias.repos]` no TOML (ou no legado `[backlog.repos]`)."""
        self.pending.repos[projeto.strip().lower()] = repo.strip()
        return {"ok": True, "project": projeto, "repo": repo}

    def _gravar_projeto(self, projeto: str, dados: dict[str, Any]) -> dict[str, Any]:
        """Registro de projetos em memoria + o `.md` correspondente."""
        from aya.pendencias.config import ProjetoConfig

        entrada = ProjetoConfig.model_validate({**dados, "nome": projeto})
        atual = self.pending.projeto(projeto)
        if atual is None:
            self.pending.projetos.append(entrada)
        else:
            self.pending.projetos = [
                entrada if str(p.nome).strip().lower() == projeto.strip().lower() else p
                for p in self.pending.projetos
            ]
        return entrada.model_dump()

    def _apagar_projeto(self, projeto: str) -> dict[str, Any]:
        """Tira o projeto do registro em memoria (o TOML e' reescrito pelo pai)."""
        alvo = projeto.strip().lower()
        self.pending.projetos = [
            p for p in self.pending.projetos if str(p.nome).strip().lower() != alvo
        ]
        self.pending.repos.pop(alvo, None)
        return {"ok": True, "project": projeto}

    def _persistir_projetos(self) -> str:
        """Grava `[[pendencias.projetos]]` no TOML; devolve o aviso do que houve.

        O painel (`control/settings.py`) e' quem sabe reescrever a lista de
        tabelas sem destruir comentario -- aqui so' chamamos. Sem Control
        Center (ou sem caminho de config), a memoria ja' foi atualizada e a
        gravacao fica para a proxima vez: devolvemos o motivo em vez de fingir.
        """
        caminho = str(getattr(self.motor_cfg, "config_file", "") or "").strip()
        if not caminho:
            return "config sem caminho: a mudanca de projeto vale ate' o restart"
        try:
            from pathlib import Path

            from aya.control.settings import update

            update(
                Path(caminho),
                "pendencias",
                "projetos",
                [p.model_dump() for p in self.pending.projetos],
                cfg=self.motor_cfg,
            )
        except Exception as exc:
            logger.warning("pendencias: gravar projetos no TOML falhou: %s", exc)
            return f"projetos atualizados, mas nao gravei no TOML: {exc}"
        return ""

    # ------------------------------------------------------------------ leitura
    def snapshot(self) -> dict[str, Any]:
        return self.facade().snapshot()

    def list_items(self, include_concluded: bool = True) -> list[dict[str, Any]]:
        return self.facade().list_items(include_concluded=include_concluded)

    def find_by_text(self, texto: str, *, projeto: str = "") -> list[dict[str, Any]]:
        """Itens cujo titulo casa com o texto (forma normalizada da fonte).

        Casar por texto e' o que dispensa o número quando a pessoa diz "apaga a
        tarefa comprar leite". A comparacao e' a mesma ``fingerprint`` da
        sincronizacao (sem caixa/acento/pontuacao), entao "Comprar LEITE" e
        "comprar leite" sao o mesmo item. Devolve **todos** os candidatos:
        quem decide se a ambiguidade e' erro e' o chamador.

        ``projeto`` restringe a busca: o mesmo texto em dois projetos deixa de
        ser ambiguidade quando a frase diz de qual deles se trata.
        """
        from aya.pendencias.service import fingerprint

        alvo = fingerprint(texto)
        if not alvo:
            return []
        escopo = " ".join(str(projeto or "").split()).lower()
        return [
            item
            for item in self.list_items(include_concluded=True)
            if fingerprint(str(item.get("title") or "")) == alvo
            and (not escopo or str(item.get("project") or "").strip().lower() == escopo)
        ]

    # ------------------------------------------------------------------ escrita
    def add(self, texto: str, projeto: str = "") -> dict[str, Any]:
        """Item novo pelo chat/voz. ``projeto`` vazio = item solto."""
        item = self.facade().add(texto, projeto)
        self._avisar(
            event="added",
            id=str(item.get("id") or ""),
            project=str(item.get("project") or ""),
            status=str(item.get("status") or ""),
            ok=True,
        )
        return item

    def run(self, item_id: int) -> dict[str, Any]:
        item = self.facade().run(int(item_id))
        self._avisar(
            event="queued", id=str(item_id), status=str(item.get("status") or ""), ok=True
        )
        return item

    def remove(self, item_id: int) -> bool:
        removido = self.facade().remove(int(item_id))
        if removido:
            self._avisar(event="removed", id=str(item_id), ok=True)
        return removido

    def concluir(self, item_id: int) -> dict[str, Any]:
        item = self.facade().concluir(int(item_id))
        self._avisar(
            event="done",
            id=str(item_id),
            project=str(item.get("project") or ""),
            status=str(item.get("status") or ""),
            ok=True,
        )
        return item

    def set_item(self, item_id: int, campos: dict[str, Any]) -> dict[str, Any]:
        item = self.facade().set_item(int(item_id), dict(campos or {}))
        self._avisar(event="edited", id=str(item_id), ok=True)
        return item

    def set_repo(self, projeto: str, repo: str) -> dict[str, Any]:
        """Projeto sem repositorio: o TOML e' a fonte (o card pede)."""
        from aya.pendencias.repos import validate_repo

        validate_repo(repo)
        resultado = self.facade().set_repo(projeto, repo)
        self._avisar(event="repo", project=projeto, ok=True)
        return resultado

    def salvar_projeto(self, projeto: dict[str, Any]) -> dict[str, Any]:
        """Cria/atualiza um projeto (valida tipo+executor antes de gravar)."""
        resultado = self.facade().salvar_projeto(dict(projeto or {}))
        aviso = self._persistir_projetos()
        self._avisar(
            event="project",
            project=str(resultado.get("project") or ""),
            ok=True,
            note=aviso,
        )
        return {**resultado, "note": aviso}

    def editar_texto(self, item_id: int, texto: str) -> dict[str, Any]:
        """Troca o texto do item e avisa a tela."""
        item = self.facade().editar_texto(int(item_id), texto)
        self._avisar(
            event="edited",
            id=str(item_id),
            project=str(item.get("project") or ""),
            status=str(item.get("status") or ""),
            ok=True,
        )
        return item

    def mover(self, item_id: int, projeto: str, *, escopo: str = "") -> dict[str, Any]:
        """Muda o item de projeto e avisa a tela (o grupo antigo e o novo).

        ``projeto`` e' o **destino**; ``escopo`` e' o projeto de onde o item
        sai, quando o pedido citou os dois ("move a tarefa X **do projeto** A
        **para o projeto** B"). Sem o escopo, um texto que existe em dois
        projetos vira "mais de uma pendencia com esse texto" — e a frase ja'
        tinha dito qual.
        """
        item = self.facade().mover(int(item_id), projeto, escopo=escopo)
        self._avisar(
            event="moved",
            id=str(item_id),
            project=str(item.get("project") or ""),
            ok=True,
        )
        return item

    def renomear_projeto(self, projeto: str, novo: str) -> dict[str, Any]:
        """Renomeia o projeto: `.md`, itens, registro e TOML, na mesma ordem.

        O arquivo e' a fonte: o `.md` muda de nome primeiro (o titulo `# ...`
        tambem), depois os itens trocam de grupo no banco e o registro e'
        reescrito. Renomear para um nome que ja' existe e' ``ValueError`` —
        juntar dois projetos esconderia itens sem a pessoa saber.
        """
        nome = " ".join(str(projeto or "").split())
        alvo = " ".join(str(novo or "").split())
        if not nome or not alvo:
            raise ValueError("informe o projeto e o novo nome")
        if nome.lower() == alvo.lower():
            raise ValueError("o nome novo e' igual ao atual")
        if self.pending.projeto(alvo) is not None:
            raise ValueError(f"ja' existe um projeto chamado {alvo}")
        resultado = self.facade().renomear_projeto(nome, alvo)
        aviso = self._persistir_projetos()
        self._avisar(
            event="project_renamed",
            project=alvo,
            ok=True,
            note=aviso,
        )
        return {**resultado, "note": aviso}

    def remover_projeto(self, projeto: str) -> dict[str, Any]:
        """Apaga o projeto (itens, `.md` para o lixo e registro no TOML)."""
        resultado = self.facade().remover_projeto(projeto, trash=self._trash())
        aviso = self._persistir_projetos()
        self._avisar(
            event="project_removed",
            project=str(resultado.get("project") or projeto),
            ok=True,
            note=aviso,
        )
        return {**resultado, "note": aviso}

    def sync(self) -> dict[str, Any]:
        """Le' os `.md` das fontes e grava os itens (offline, sem rede)."""
        return self.facade().sync()

    async def sync_async(self) -> dict[str, Any]:
        # A leitura e' de arquivo: nao vale um thread pool so' para isso.
        return self.facade().sync()

    # ------------------------------------------------------- contrato do agente
    def pending_create(self, texto: str, projeto: str = "") -> dict[str, Any]:
        """Corpo da ferramenta ``anotar_pendencia`` (chamada pelo agente).

        Diferenca de contrato em relacao a ``add``: projeto desconhecido vira
        ``ValueError`` com a lista de projetos, porque quem le' e' o modelo —
        mensagem generica faria ele tentar de novo igual.
        """
        nome = " ".join(str(projeto or "").split())
        if nome:
            conhecidos = {
                str(grupo.get("project") or "").strip()
                for grupo in (self.snapshot().get("groups") or [])
            }
            # O registro (`[[pendencias.projetos]]`) tambem vale: projeto criado
            # agora aparece la' antes de a primeira leitura dos `.md` rodar (a
            # tela pede sync depois), e o item pode ir direto nele.
            conhecidos.update(
                str(p.nome).strip()
                for p in self.pending.projetos
                if str(p.nome).strip()
            )
            if nome not in conhecidos:
                disponiveis = ", ".join(sorted(c for c in conhecidos if c)) or "nenhum"
                raise ValueError(
                    f"projeto desconhecido: {nome} (existem: {disponiveis}). "
                    "Use um deles ou omita o projeto."
                )
        return self.add(texto, nome)

    def pending_edit(self, acao: str, **campos: Any) -> dict[str, Any]:
        """Corpo das ferramentas de pendencia que **mudam** o que ja' existe.

        Um so' ponto de entrada (``add | done | remove | edit | move |
        project_add | project_edit | project_remove``) porque o modelo escolhe
        a acao como campo: oito ferramentas quase iguais gastariam descricao e
        contexto. Cada acao devolve ``{"ok", "action", "message",
        "item"|"project"}`` pronto para o modelo repassar; erro de regra
        levanta ``ValueError``, que a ferramenta converte em resposta (nao em
        excecao).

        O atalho de conversa (``parse_pending_intent``) e o ``POST
        /pendencias/edit`` entram por aqui tambem: corpo unico, tres caminhos.
        """
        verbo = str(acao or "").strip().lower()
        if verbo in {"add", "nova", "novo", "criar"}:
            texto = str(campos.get("texto") or campos.get("text") or "").strip()
            if not texto:
                raise ValueError("texto vazio: descreva a pendencia")
            item = self.pending_create(texto, str(campos.get("projeto") or ""))
            return {"ok": True, "action": "add", "item": item, "message": "anotada"}
        if verbo in {"done", "concluir", "fechar"}:
            item = self.concluir(self._alvo(campos, escopo=campos.get("projeto")))
            return {"ok": True, "action": "done", "item": item, "message": "concluida"}
        if verbo in {"remove", "remover", "apagar", "delete"}:
            item_id = self._alvo(campos, escopo=campos.get("projeto"))
            removido = self.remove(item_id)
            if not removido:
                raise ValueError(f"item #{item_id} nao existe")
            return {
                "ok": True,
                "action": "remove",
                "id": item_id,
                "message": "removida",
            }
        if verbo in {"edit", "editar", "renomear", "renomeia"}:
            novo = str(campos.get("novo") or campos.get("texto_novo") or "").strip()
            if not novo:
                raise ValueError("diga o novo texto do item (\"… para <texto>\")")
            item = self.editar_texto(self._alvo(campos, escopo=campos.get("projeto")), novo)
            return {"ok": True, "action": "edit", "item": item, "message": "editada"}
        if verbo in {"move", "mover", "mudar_projeto"}:
            nome = " ".join(str(campos.get("projeto") or "").split())
            if not nome:
                raise ValueError("informe o projeto de destino")
            item = self.mover(
                self._alvo(campos, escopo=campos.get("escopo")),
                nome,
                escopo=str(campos.get("escopo") or ""),
            )
            return {"ok": True, "action": "move", "item": item, "message": "movida"}
        if verbo in {"project_add", "projeto", "novo_projeto", "criar_projeto"}:
            dados = dict(campos.get("projeto_dados") or {})
            nome = str(campos.get("projeto") or campos.get("nome") or "").strip()
            if not nome:
                raise ValueError("projeto vazio (informe o nome)")
            dados["nome"] = nome
            if campos.get("descricao"):
                dados.setdefault("descricao", campos["descricao"])
            if campos.get("executor"):
                dados.setdefault("executor", campos["executor"])
            if campos.get("repo"):
                dados.setdefault("repo", campos["repo"])
            salvo = self.salvar_projeto(dados)
            # "cria o projeto X e coloca a tarefa Y": o projeto nasce ja' com o
            # item dentro. Sem isso, o atalho de conversa criava o projeto e
            # **perdia** a tarefa (o modelo, quando tentava, recebia "projeto
            # desconhecido" se a criacao ainda nao tivesse chegado no card).
            item_inicial = " ".join(str(campos.get("texto") or "").split())
            item_do_projeto: dict[str, Any] | None = None
            if item_inicial:
                item_do_projeto = self.add(item_inicial, nome)
            return {
                "ok": True,
                "action": "project_add",
                "project": nome,
                "item": item_do_projeto,
                "result": salvo,
                "message": "projeto salvo",
            }
        if verbo in {"project_edit", "editar_projeto", "renomear_projeto"}:
            nome = " ".join(str(campos.get("projeto") or campos.get("nome") or "").split())
            novo = " ".join(str(campos.get("novo") or "").split())
            if not nome or not novo:
                raise ValueError("diga o projeto e o novo nome (\"renomeia o projeto X para Y\")")
            salvo = self.renomear_projeto(nome, novo)
            return {
                "ok": True,
                "action": "project_edit",
                "project": novo,
                "result": salvo,
                "message": "projeto renomeado",
            }
        if verbo in {"project_remove", "apagar_projeto", "remover_projeto"}:
            # `projeto` e' o nome; `novo`/`projetos` chegam do atalho de
            # conversa quando a pessoa cita mais de um ("apaga os projetos aya
            # e gaia"). A lista tem precedencia e e' aplicada numa chamada so'
            # para o pedido nao virar N respostas.
            nomes = [str(n).strip() for n in (campos.get("projetos") or []) if str(n).strip()]
            unico = str(campos.get("projeto") or campos.get("nome") or campos.get("novo") or "").strip()
            if unico:
                nomes = [unico, *[n for n in nomes if n.lower() != unico.lower()]]
            if not nomes:
                raise ValueError("projeto vazio (informe o nome)")
            apagados: list[dict[str, Any]] = []
            removidos = 0
            for nome in nomes:
                # Projeto desconhecido e' erro **antes** de apagar os outros:
                # parar no meio deixaria metade do pedido feito calado.
                apagado = self.remover_projeto(nome)
                apagados.append(apagado)
                removidos += int(apagado.get("items") or 0)
            return {
                "ok": True,
                "action": "project_remove",
                "project": ", ".join(nomes),
                "result": {"items": removidos, "projects": apagados},
                "message": "projeto apagado" if len(nomes) == 1 else "projetos apagados",
            }
        raise ValueError(
            f"acao desconhecida: {verbo or '(vazia)'} "
            "(use add, done, remove, project_add ou project_remove)"
        )

    @staticmethod
    def _id(campos: dict[str, Any]) -> int:
        """Id inteiro do pedido; ``ValueError`` explicita quando falta/nao e' numero.

        ``0`` conta como **ausente**: o atalho de conversa e a ferramenta mandam
        ``id`` sempre, e quando o alvo veio por texto o valor e' ``0``. Tratar
        zero como id de verdade dava "item #0 nao existe" em todo pedido por
        texto.
        """
        bruto = campos.get("id", campos.get("item_id"))
        if isinstance(bruto, bool) or bruto is None:
            raise ValueError("informe o id do item")
        try:
            numero = int(str(bruto).lstrip("#").strip() or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"id invalido: {bruto!r}") from exc
        if numero <= 0:
            raise ValueError("informe o id do item")
        return numero

    def _alvo(self, campos: dict[str, Any], *, escopo: Any = None) -> int:
        """Id do item: pelo número ou pelo texto exato (pedido em português).

        O parser de intenção entrega um dos dois: "apaga a pendência 12" tem
        id, "exclui a tarefa comprar leite" tem texto. Ambiguidade (dois itens
        com o mesmo texto) e' ``ValueError`` — apagar o errado e' pior que
        pedir o número.

        ``escopo`` restringe a busca ao projeto citado ("remove a tarefa
        enviar prova **do projeto doutorado**"). Em ``move`` o ``projeto`` do
        payload é o **destino**, então quem chama passa o projeto de origem em
        ``escopo``.
        """
        bruto = campos.get("id", campos.get("item_id"))
        if bruto is not None and not isinstance(bruto, bool):
            marca = str(bruto).lstrip("#").strip()
            if marca and marca != "0":
                return self._id(campos)
        texto = " ".join(str(campos.get("texto") or "").split())
        if not texto:
            raise ValueError("informe o id do item")
        achados = self.find_by_text(texto, projeto=str(escopo or ""))
        if not achados:
            raise ValueError(f"nao achei nenhuma pendencia com o texto: {texto}")
        if len(achados) > 1:
            numeros = ", ".join(f"#{item.get('id')}" for item in achados)
            raise ValueError(
                f"mais de uma pendencia com esse texto ({numeros}); "
                "diga o número do item"
            )
        return int(achados[0].get("id") or 0)


__all__ = ["PendenciasService", "config_do_motor"]
