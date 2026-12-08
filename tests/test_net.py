"""`aya.net`: o mecanismo HTTP/JSON e de credenciais, sem rede de verdade."""

from __future__ import annotations

import httpx
import pytest

from aya.net import EnvSource, HttpJsonError, JsonClient, load_env_file


class ErroDeDominio(RuntimeError):
    pass


def _cliente(handler, **kwargs) -> tuple[JsonClient, list[httpx.Request]]:
    vistos: list[httpx.Request] = []

    def envolver(request: httpx.Request) -> httpx.Response:
        vistos.append(request)
        return handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(envolver))
    return JsonClient(http=http, erro=ErroDeDominio, **kwargs), vistos


# --------------------------------------------------------------------- URL
async def test_url_relativa_junta_base_url_sem_barra_dupla():
    cliente, vistos = _cliente(
        lambda request: httpx.Response(200, json={"ok": True}),
        base_url="https://exemplo.supabase.co/",
    )
    await cliente.get("/rest/v1/notes", params={"select": "id"})
    assert str(vistos[0].url).startswith("https://exemplo.supabase.co/rest/v1/notes?")
    assert vistos[0].url.params["select"] == "id"
    await cliente.aclose()


async def test_url_absoluta_e_usada_como_esta():
    cliente, vistos = _cliente(
        lambda request: httpx.Response(200, json={}),
        base_url="https://ignorada.exemplo",
    )
    await cliente.get("https://api.x.com/2/tweets")
    assert str(vistos[0].url) == "https://api.x.com/2/tweets"
    await cliente.aclose()


# -------------------------------------------------------------- corpo/metodo
async def test_metodo_json_e_data_form_viajam_como_pedido():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            if request.headers.get("content-type", "").startswith(
                "application/x-www-form-urlencoded"
            ):
                return httpx.Response(200, json={"form": True})
            return httpx.Response(200, json={"json": True})
        return httpx.Response(200, json={})

    cliente, vistos = _cliente(handler, base_url="https://api.exemplo")
    assert await cliente.request("POST", "/json", json={"a": 1}) == {"json": True}
    assert await cliente.request("POST", "/form", data={"b": "2"}) == {"form": True}
    assert vistos[0].method == "POST"
    assert vistos[1].content == b"b=2"
    await cliente.aclose()


async def test_headers_callable_e_chamado_a_cada_requisicao():
    tokens = iter(["um", "dois"])

    def cabecalhos() -> dict[str, str]:
        return {"Authorization": f"Bearer {next(tokens)}"}

    cliente, vistos = _cliente(
        lambda request: httpx.Response(200, json={}), headers=cabecalhos
    )
    await cliente.get("https://api.exemplo/1")
    await cliente.get("https://api.exemplo/2")
    assert vistos[0].headers["authorization"] == "Bearer um"
    assert vistos[1].headers["authorization"] == "Bearer dois"
    await cliente.aclose()


async def test_headers_do_call_sobrepoem_os_do_cliente():
    cliente, vistos = _cliente(
        lambda request: httpx.Response(200, json={}),
        headers={"X-Fixo": "1", "X-Troca": "velho"},
    )
    await cliente.get("https://api.exemplo", headers={"X-Troca": "novo"})
    assert vistos[0].headers["x-fixo"] == "1"
    assert vistos[0].headers["x-troca"] == "novo"
    await cliente.aclose()


# --------------------------------------------------------------------- erro
async def test_status_nao_2xx_levanta_a_classe_do_dominio_com_detalhe():
    cliente, _ = _cliente(
        lambda request: httpx.Response(403, json={"detail": "no scope"}),
        base_url="https://api.x.com",
    )
    with pytest.raises(ErroDeDominio, match=r"api\.x\.com respondeu 403: no scope"):
        await cliente.get("/2/tweets")
    await cliente.aclose()


async def test_status_nao_2xx_sem_json_usa_o_texto_cortado():
    cliente, _ = _cliente(
        lambda request: httpx.Response(500, text="boom\n" + "x" * 400),
        base_url="https://api.exemplo",
    )
    with pytest.raises(ErroDeDominio, match="respondeu 500: boom"):
        await cliente.get("/x")
    await cliente.aclose()


async def test_erro_de_conexao_vira_o_erro_do_dominio():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem rede")

    cliente, _ = _cliente(handler, base_url="https://api.exemplo")
    with pytest.raises(ErroDeDominio, match=r"falha ao conectar em api\.exemplo"):
        await cliente.get("/x")
    await cliente.aclose()


async def test_erro_padrao_e_httpjsonerror():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "nao achei"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cliente = JsonClient("https://api.exemplo", http=http)
    with pytest.raises(HttpJsonError, match="404: nao achei"):
        await cliente.get("/x")
    await cliente.aclose()


async def test_erro_carrega_status_e_detalhe_para_o_dominio():
    cliente, _ = _cliente(
        lambda request: httpx.Response(403, json={"title": "Forbidden", "detail": "no scope"}),
        base_url="https://api.x.com",
    )
    with pytest.raises(ErroDeDominio) as capturado:
        await cliente.get("/2/tweets")
    assert capturado.value.status == 403
    assert capturado.value.detalhe == "no scope"
    await cliente.aclose()


async def test_erro_de_transporte_nao_tem_status():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem rede")

    cliente, _ = _cliente(handler, base_url="https://api.exemplo")
    with pytest.raises(ErroDeDominio) as capturado:
        await cliente.get("/x")
    assert capturado.value.status is None
    await cliente.aclose()


# --------------------------------------------------------------------- JSON
async def test_corpo_vazio_devolve_dict_vazio():
    cliente, _ = _cliente(lambda request: httpx.Response(204))
    assert await cliente.get("https://api.exemplo") == {}
    await cliente.aclose()


async def test_lista_e_devolvida_como_lista():
    cliente, _ = _cliente(lambda request: httpx.Response(200, json=[{"id": "a"}]))
    assert await cliente.get("https://api.exemplo") == [{"id": "a"}]
    await cliente.aclose()


async def test_ac_corpo_de_quem_nao_e_dono():
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    cliente = JsonClient("https://api.exemplo", http=http)
    await cliente.aclose()
    # Nao fechou o http injetado: ele continua utilizavel.
    response = await http.get("https://api.exemplo")
    assert response.status_code == 200
    await http.aclose()


# ---------------------------------------------------------------- credenciais
def test_load_env_file_ignora_comentario_no_fim_da_linha(tmp_path):
    arquivo = tmp_path / ".env"
    arquivo.write_text(
        "CHAVE=sb_secret_xxx  # PREENCHER\n"
        'TOKEN="a#b"\n'
        "# linha inteira de comentario\n",
        encoding="utf-8",
    )
    dados = load_env_file(arquivo)
    assert dados["CHAVE"] == "sb_secret_xxx"
    assert dados["TOKEN"] == "a#b"


def test_load_env_file_ausente_devolve_vazio(tmp_path):
    assert load_env_file(tmp_path / "nao-existe.env") == {}


def test_env_source_arquivo_vence_o_ambiente(tmp_path, monkeypatch):
    arquivo = tmp_path / ".env"
    arquivo.write_text("CHAVE=do-arquivo\n", encoding="utf-8")
    monkeypatch.setenv("CHAVE", "do-ambiente")
    assert EnvSource(arquivo).get("CHAVE") == "do-arquivo"


def test_env_source_cai_para_o_ambiente_quando_arquivo_esta_vazio(
    tmp_path, monkeypatch
):
    arquivo = tmp_path / ".env"
    arquivo.write_text("CHAVE=\n", encoding="utf-8")
    monkeypatch.setenv("CHAVE", "do-ambiente")
    assert EnvSource(arquivo).get("CHAVE") == "do-ambiente"


def test_env_source_resolve_arquivos_em_ordem_e_por_nome(tmp_path):
    primeiro = tmp_path / "primeiro.env"
    primeiro.write_text("OUTRA=1\n", encoding="utf-8")
    segundo = tmp_path / "segundo.env"
    segundo.write_text("CHAVE=do-segundo\n", encoding="utf-8")
    fonte = EnvSource(primeiro, segundo)
    # Primeiro nome que existe vence; o arquivo onde ele mora nao importa.
    assert fonte.get("CHAVE", "OUTRA") == "do-segundo"
    assert fonte.get("AUSENTE", "OUTRA") == "1"


def test_env_source_sem_nada_preenchido_devolve_vazio(tmp_path, monkeypatch):
    monkeypatch.delenv("CHAVE", raising=False)
    assert EnvSource(tmp_path / "nao.env").get("CHAVE") == ""
