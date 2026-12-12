"""AppContext: the object every service/router receives. Services are attached
lazily during app assembly so modules cannot import each other circularly."""

from __future__ import annotations

from typing import Any

from .config import Config
from .db import Database
from .events import EventBus


class AppContext:
    def __init__(self, config: Config, db: Database, bus: EventBus):
        self.config = config
        self.db = db
        self.bus = bus
        # Core services (set in main.build_app)
        self.settings: Any = None
        self.vault: Any = None
        self.router: Any = None
        self.sessions: Any = None
        self.runs: Any = None
        self.projects: Any = None
        self.providers: Any = None
        self.automations: Any = None
        self.scheduler: Any = None
        self.memory: Any = None
        self.dreaming: Any = None
        self.skills: Any = None
        self.notifications: Any = None
        self.onboarding: Any = None
        self.voice: Any = None
        self.telegram: Any = None
        self.proactivity: Any = None
        self.runtime: Any = None
        self.subagents: Any = None
        self.selfedit: Any = None
        self.github: Any = None
        self.integrations: Any = None
        self.claude_hosts: Any = None
        self.backup: Any = None

    def attach(self, **services: Any) -> AppContext:
        for name, svc in services.items():
            setattr(self, name, svc)
        return self
