"""Control Center: camada de gerencia sobre o nucleo da Aya.

Nada aqui conhece HTTP, asyncio de servidor ou a UI. Sao funcoes puras (ou
quase) que recebem ``Config``/``MemoryStore`` e devolvem dicionarios prontos
para JSON. A regra do repo continua valendo: um unico processo escritor, um
unico SQLite, segredos so no ``.env``.

Este pacote NAO agenda nada. Ele observa o que o ``Orchestrator`` executa e
descreve o que esta configurado; o agendador unico (``controller/scheduler.py``)
e o dono de disparar.
"""

from aya.control.runs import record_run

__all__ = ["record_run"]
