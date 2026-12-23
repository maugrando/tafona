"""Bergamota — adestramento e cuidados do Border Collie da fazenda.

Módulo no mesmo container do Rótulos e da C2M, com banco próprio (bergamota.db).
Sem login no app: o controle de acesso é da infraestrutura, na frente do app.
Cada registro é um documento JSON (coleção + id); as views deixam o banco fácil de ler por SQL.
"""
import json
import logging
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

import ovelhas  # mesma chave de push (dados/ovelhas-vapid.pem), fuso e hora do aviso

log = logging.getLogger("bergamota")

BASE = Path(__file__).parent
ESTATICOS = BASE / "static" / "bergamota"
DADOS = Path(os.environ.get("TAFONA_DADOS", "/dados"))
DB = DADOS / "bergamota.db"
COLECOES = {"dog", "logs", "weights", "health", "days"}
ID_OK = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
ARQUIVOS = {
    "app.js": "text/javascript", "conteudo.js": "text/javascript",
    "cena.webp": "image/webp", "icone.png": "image/png", "icone-512.png": "image/png",
    "manifest.json": "application/manifest+json",
}

router = APIRouter()


def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def criar_banco():
    DADOS.mkdir(parents=True, exist_ok=True)
    with closing(db()) as con, con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS docs (
                colecao TEXT NOT NULL, id TEXT NOT NULL, dados TEXT NOT NULL,
                em TEXT NOT NULL DEFAULT (datetime('now')), PRIMARY KEY (colecao, id));
            CREATE TABLE IF NOT EXISTS config (chave TEXT PRIMARY KEY, valor TEXT);
            CREATE TABLE IF NOT EXISTS push_inscricoes (
                endpoint TEXT PRIMARY KEY, p256dh TEXT NOT NULL, auth TEXT NOT NULL, aparelho TEXT,
                em TEXT NOT NULL DEFAULT (datetime('now')));
            CREATE VIEW IF NOT EXISTS perfil AS SELECT dados FROM docs WHERE colecao = 'dog' AND id = 'perfil';
            CREATE VIEW IF NOT EXISTS treinos AS SELECT id, json_extract(dados,'$.data') AS data, json_extract(dados,'$.aula') AS aula,
                json_extract(dados,'$.nota') AS nota, json_extract(dados,'$.seg') AS segundos, json_extract(dados,'$.cliques') AS cliques
                FROM docs WHERE colecao = 'logs';
            CREATE VIEW IF NOT EXISTS pesos AS SELECT id, json_extract(dados,'$.data') AS data, json_extract(dados,'$.kg') AS kg
                FROM docs WHERE colecao = 'weights';
            CREATE VIEW IF NOT EXISTS saude AS SELECT id, json_extract(dados,'$.tipo') AS tipo, json_extract(dados,'$.titulo') AS titulo,
                json_extract(dados,'$.data') AS data, json_extract(dados,'$.feito') AS feito FROM docs WHERE colecao = 'health';
            """
        )
        # dados de partida (só com o banco vazio): perfil e protocolo que o veterinário passou
        if con.execute("SELECT COUNT(*) FROM docs").fetchone()[0] == 0:
            inicial = json.loads((BASE / "bergamota_inicial.json").read_text(encoding="utf-8"))
            for colecao, itens in inicial.items():
                for id_, dados in itens.items():
                    con.execute("INSERT INTO docs (colecao, id, dados) VALUES (?,?,?)",
                                (colecao, id_, json.dumps(dados, ensure_ascii=False)))


def _confere(colecao, id_):
    if colecao not in COLECOES or not ID_OK.match(id_):
        raise HTTPException(404, "registro inválido")


@router.get("/bergamota")
def pagina():
    return FileResponse(BASE / "bergamota.html", headers={"Cache-Control": "no-cache"})


@router.get("/bergamota/sw.js")
def service_worker():
    return FileResponse(ESTATICOS / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/bergamota"})


@router.get("/bergamota/{arquivo}")
def estatico(arquivo: str):
    if arquivo not in ARQUIVOS:
        raise HTTPException(404)
    return FileResponse(ESTATICOS / arquivo, media_type=ARQUIVOS[arquivo], headers={"Cache-Control": "no-cache"})


@router.get("/api/bergamota")
def tudo():
    saida = {c: {} for c in COLECOES}
    with closing(db()) as con:
        for r in con.execute("SELECT colecao, id, dados FROM docs"):
            saida[r["colecao"]][r["id"]] = json.loads(r["dados"])
    return saida


# ---------------------------------------------------------------- avisos e notificações (Web Push)
def _data(s):
    try:
        return date.fromisoformat(str(s))
    except ValueError:
        return None


def _avisos():
    """O que está pendente agora: vacina/vermífugo (da véspera em diante), semana sem treino e peso."""
    hoje = datetime.now(ovelhas.FUSO).date()
    saida = []
    with closing(db()) as con:
        for r in con.execute("SELECT titulo, data FROM saude WHERE feito IS NULL ORDER BY data"):
            d = _data(r["data"])
            if not d or d > hoje + timedelta(days=1):
                continue
            n = (hoje - d).days
            quando = "é amanhã" if n < 0 else "é hoje" if n == 0 else "era ontem" if n == 1 else f"atrasado há {n} dias"
            saida.append({"tipo": "saude", "texto": f"{r['titulo']}: {quando}"})
        # o Mau não mora na fazenda: treino só vira lembrete depois de uma semana parado
        ultimo = _data(con.execute("SELECT MAX(data) FROM treinos").fetchone()[0])
        if ultimo and (hoje - ultimo).days >= 7:
            saida.append({"tipo": "treino", "texto": f"Faz {(hoje - ultimo).days} dias sem treinar"})
        peso = _data(con.execute("SELECT MAX(data) FROM pesos").fetchone()[0])
        perfil = con.execute("SELECT dados FROM perfil").fetchone()
        nasc = _data(json.loads(perfil["dados"]).get("nasc")) if perfil else None
        prazo = 15 if not nasc or (hoje - nasc).days < 180 else 30
        if not peso or (hoje - peso).days >= prazo:
            saida.append({"tipo": "peso", "texto": "Pesar, para acertar a ração"})
    return saida


@router.get("/api/bergamota/avisos")
def avisos():
    a = _avisos()
    return {"avisos": a, "pendentes": len(a)}


@router.get("/api/bergamota/push/chave")
def push_chave():
    return {"chave": ovelhas._vapid_publica()}


@router.post("/api/bergamota/push/inscrever")
async def push_inscrever(req: Request):
    b = await req.json()
    sub = b.get("inscricao") or {}
    chaves = sub.get("keys") or {}
    if not str(sub.get("endpoint", "")).startswith("https://") or not chaves.get("p256dh") or not chaves.get("auth"):
        raise HTTPException(400, "inscrição incompleta")
    with closing(db()) as con, con:
        con.execute("INSERT OR REPLACE INTO push_inscricoes (endpoint, p256dh, auth, aparelho) VALUES (?,?,?,?)",
                    (sub["endpoint"], chaves["p256dh"], chaves["auth"], str(b.get("aparelho", ""))[:120]))
    return {"ok": True}


@router.post("/api/bergamota/push/sair")
async def push_sair(req: Request):
    b = await req.json()
    with closing(db()) as con, con:
        con.execute("DELETE FROM push_inscricoes WHERE endpoint = ?", (str(b.get("endpoint", "")),))
    return {"ok": True}


def _enviar_push(lista):
    """Manda o resumo para os aparelhos inscritos. Retorna (enviados, falhas)."""
    from pywebpush import WebPushException, webpush
    carga = json.dumps({"titulo": "Bergamota", "corpo": "\n".join(a["texto"] for a in lista) or "Tudo em dia. Os avisos chegam aqui às 7h.",
                        "pendentes": len(lista)}, ensure_ascii=False)
    with closing(db()) as con:
        inscritos = con.execute("SELECT endpoint, p256dh, auth FROM push_inscricoes").fetchall()
    ok = falha = 0
    for i in inscritos:
        try:
            webpush({"endpoint": i["endpoint"], "keys": {"p256dh": i["p256dh"], "auth": i["auth"]}}, carga,
                    vapid_private_key=ovelhas._vapid(), vapid_claims={"sub": ovelhas.VAPID_CONTATO}, ttl=12 * 3600, timeout=15)
            ok += 1
        except WebPushException as e:
            falha += 1
            codigo = getattr(e.response, "status_code", None)
            log.warning("push falhou (%s): %s", codigo, e)
            if codigo in (404, 410):   # inscrição morta (app removido ou permissão retirada)
                with closing(db()) as con, con:
                    con.execute("DELETE FROM push_inscricoes WHERE endpoint = ?", (i["endpoint"],))
        except Exception as e:
            falha += 1
            log.warning("push falhou: %s", e)
    return ok, falha


@router.post("/api/bergamota/push/teste")
def push_teste():
    ok, falha = _enviar_push(_avisos())
    if not ok and not falha:
        raise HTTPException(400, "nenhum aparelho inscrito")
    return {"enviados": ok, "falhas": falha}


def _aviso_do_dia():
    """Uma vez por dia, a partir das 7h (Brasília), se houver algo pendente."""
    agora = datetime.now(ovelhas.FUSO)
    if agora.hour < ovelhas.HORA_PUSH:
        return
    dia = agora.date().isoformat()
    with closing(db()) as con:
        ultimo = con.execute("SELECT valor FROM config WHERE chave = 'push_ultimo_dia'").fetchone()
    if ultimo and ultimo[0] == dia:
        return
    lista = _avisos()
    # saúde avisa no dia; treino e peso, sozinhos, só na sexta, para não virar cobrança diária
    if any(a["tipo"] == "saude" for a in lista) or (lista and agora.weekday() == 4):
        _enviar_push(lista)
    with closing(db()) as con, con:
        con.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES ('push_ultimo_dia', ?)", (dia,))


def _laco_push():
    while True:
        try:
            _aviso_do_dia()
        except Exception:
            log.exception("laço de push do Bergamota")
        time.sleep(600)


def iniciar_push():
    if os.environ.get("TAFONA_SEM_PUSH"):
        return
    threading.Thread(target=_laco_push, name="push-bergamota", daemon=True).start()


# ---------------------------------------------------------------- gravação
@router.post("/api/bergamota/{colecao}/{id_}")
async def salvar(colecao: str, id_: str, req: Request):
    _confere(colecao, id_)
    corpo = await req.body()
    if len(corpo) > 20000:
        raise HTTPException(413, "registro grande demais")
    try:
        dados = json.loads(corpo)
    except ValueError:
        raise HTTPException(400, "formato inválido")
    if not isinstance(dados, dict):
        raise HTTPException(400, "formato inválido")
    with closing(db()) as con, con:
        con.execute("INSERT INTO docs (colecao, id, dados) VALUES (?,?,?) ON CONFLICT (colecao, id) "
                    "DO UPDATE SET dados = excluded.dados, em = datetime('now')",
                    (colecao, id_, json.dumps(dados, ensure_ascii=False)))
    return {"ok": True}


@router.delete("/api/bergamota/{colecao}/{id_}")
def apagar(colecao: str, id_: str):
    _confere(colecao, id_)
    with closing(db()) as con, con:
        con.execute("DELETE FROM docs WHERE colecao = ? AND id = ?", (colecao, id_))
    return {"ok": True}
