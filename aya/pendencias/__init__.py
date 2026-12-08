"""Pendencias: os projetos e tarefas de quem instalou, despachados ao `pi`.

Todo mundo tem pendencia. Este pacote e' o que o card ``#pendencias`` desenha e
o que o chat alimenta:

* **o `.md` e' a fonte** — `# projeto` + `- item` (ou `- [x] item`); um arquivo
  por projeto, e o nome do arquivo e' o nome do projeto;
* **o banco guarda o despacho** — fila, executor, branch, PR/entregavel. O
  texto continua sendo do arquivo: reescrever o `.md` nao perde o estado;
* **cada projeto tem um executor** — ``pr`` (clone + commit + PR pelo ``pi``),
  ``pasta`` (o pi trabalha numa pasta e entrega um arquivo) ou ``manual`` (so'
  acompanhamento). ``Projeto`` em `projects.py` valida a combinacao.

Submodulos:

| Arquivo | Papel |
|---|---|
| `config.py` | `PendingConfig` (fontes, projetos, workspace, limites) |
| `markdown.py` | ler/gravar os `.md`, parse do cabecalho e dos itens |
| `extract.py` | HTML/texto -> itens (para fonte que chega em HTML) |
| `service.py` | SQL: `pending_items` (era `backlog_items`), fingerprints, prune |
| `projects.py` | `Projeto` normalizado + validacao tipo/executor |
| `repos.py` | `owner/repo` valido (sem chute de dono) |
| `job.py` | o despacho em si: clone, branch, pi, commit, push, PR |
| `worker.py` | fila de um item por vez, retomada apos restart |
| `facade.py` | a fachada que o motor e as rotas usam (snapshot/add/sync/run) |

Quem chama: `controller/pendencias.py` (servico do motor), as rotas
`/pendencias/*` (`serve/rotas/pendencias.py`) e a ferramenta
`anotar_pendencia` (`agent/tools/pendencias.py`).
"""

from __future__ import annotations

from aya.pendencias.config import PendingConfig, ProjetoConfig
from aya.pendencias.executor import Executor, ExecutorError, PiExecutor
from aya.pendencias.facade import BacklogFacade as PendenciasFacade
from aya.pendencias.facade import _normalizar_projeto
from aya.pendencias.service import BacklogService as PendenciasService
from aya.pendencias.worker import BacklogWorker as PendenciasWorker

__all__ = [
    "Executor",
    "ExecutorError",
    "PendenciasFacade",
    "PendenciasService",
    "PendenciasWorker",
    "PendingConfig",
    "PiExecutor",
    "ProjetoConfig",
    "_normalizar_projeto",
]
