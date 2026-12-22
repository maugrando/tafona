"""Bergamota — adestramento e cuidados do Border Collie da fazenda.

Módulo no mesmo container do Rótulos e da C2M, com banco próprio (bergamota.db).
Sem login no app: o controle de acesso é da infraestrutura, na frente do app.
Cada registro é um documento JSON (coleção + id); as views deixam o banco fácil de ler por SQL.
"""
import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

BASE = Path(__file__).parent
ESTATICOS = BASE / "static" / "bergamota"
DADOS = Path(os.environ.get("TAFONA_DADOS", "/dados"))
DB = DADOS / "bergamota.db"
COLECOES = {"dog", "logs", "weights", "health", "days"}
ID_OK = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
ARQUIVOS = {
    "app.js": "text/javascript", "conteudo.js": "text/javascript",
    "icone.png": "image/png", "icone-512.png": "image/png",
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
