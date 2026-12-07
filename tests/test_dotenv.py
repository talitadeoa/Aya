"""Parser de `.env`: comentario no fim da linha e aspas.

O caso que motivou o teste: `CHAVE=valor-da-chave   # <<< PREENCHER`. O leitor
antigo devolvia o valor COM o comentario; a requisicao ao Supabase ia com uma
chave suja e voltava 401 "chave nao registrada" — erro que parece de credencial
e e' de leitura de arquivo. O mesmo leitor era copiado em tres lugares (o
nucleo e os dois clients de dominio), entao a regra mora em um so.
"""

from __future__ import annotations

from pathlib import Path

from aya.config import parse_dotenv
from aya.config.env import _load_dotenv

# O valor real que quebrou a Agenda: comentario de "preencha aqui" na linha.
AGENDA = """\
# MCP "agenda" (agentes) — ver docs/MCP.md
SUPABASE_URL=https://exemplo.supabase.co
SUPABASE_SERVICE_ROLE_KEY=chave-secreta    # <<< PREENCHER (service_role)
AGENDA_USER_ID=usuario-de-exemplo
AGENDA_READ_ONLY=false          # escrita liberada
"""


def test_comentario_no_fim_da_linha_nao_entra_no_valor():
    env = parse_dotenv(AGENDA)
    assert env["SUPABASE_SERVICE_ROLE_KEY"] == "chave-secreta"
    assert env["AGENDA_READ_ONLY"] == "false"
    assert env["AGENDA_USER_ID"] == "usuario-de-exemplo"


def test_hash_sem_espaco_antes_e_valor():
    """Senha com `#` no meio continua valendo: comentario exige espaco antes."""
    assert parse_dotenv("SENHA=a#b#c\n")["SENHA"] == "a#b#c"
    assert parse_dotenv("SENHA=a #b\n")["SENHA"] == "a"


def test_aspas_protegem_o_hash():
    assert parse_dotenv('TOKEN="a#b"  # comentario\n')["TOKEN"] == "a#b"
    assert parse_dotenv("TOKEN='a#b'\n")["TOKEN"] == "a#b"


def test_aspas_sao_removidas():
    assert parse_dotenv('A="1"\nB=\'2\'\n') == {"A": "1", "B": "2"}


def test_export_e_aceito():
    assert parse_dotenv("export AYA_DEBUG=1\n")["AYA_DEBUG"] == "1"


def test_linhas_invalidas_sao_ignoradas():
    env = parse_dotenv("# so comentario\nsem igual\n= vazio\nOK=1\n")
    assert env == {"OK": "1"}


def test_aspas_sem_fecho_nao_perde_o_valor():
    assert parse_dotenv('A="sem fecho\n')["A"] == "sem fecho"


def test_load_dotenv_nao_sobrescreve_o_ambiente(tmp_path):
    arquivo = tmp_path / ".env"
    arquivo.write_text("A=do_arquivo\nB=do_arquivo\n", encoding="utf-8")
    env = {"A": "do_ambiente"}
    _load_dotenv(arquivo, env)
    assert env == {"A": "do_ambiente", "B": "do_arquivo"}


def test_load_dotenv_arquivo_ausente_nao_estoura(tmp_path):
    env: dict[str, str] = {}
    _load_dotenv(Path(tmp_path / "nao-existe.env"), env)
    assert env == {}


def test_config_load_usa_o_parser(tmp_path, monkeypatch):
    """Ponta a ponta: o que o `Config` le do `.env` ja vem limpo."""
    from aya.config import Config

    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "AYA_TELEGRAM_BOT_TOKEN=abc123   # token do bot\n", encoding="utf-8"
    )
    monkeypatch.setenv("AYA_DOTENV", str(dotenv))
    monkeypatch.setenv("AYA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("AYA_TELEGRAM_BOT_TOKEN", raising=False)
    try:
        cfg = Config.load(config_path=tmp_path / "sem.toml")
        assert cfg.telegram.bot_token == "abc123"
    finally:
        monkeypatch.delenv("AYA_TELEGRAM_BOT_TOKEN", raising=False)
