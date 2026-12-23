"""F2M · Fazenda Duas Marias — controle do rebanho bovino (corte, inseminação).

Cadastro, raça por composição (½ Angus ½ Wagyu…), banco de sêmen, inseminações (IA/IATF)
com diagnóstico de prenhez, partos, genealogia e parentesco, sanidade e movimentações.
Banco SQLite próprio em /dados/bovinos.db (separado do das ovelhas).

Avisos só de manejo reprodutivo e das repetições de sanidade que o Mau cadastra.
Nenhum protocolo sanitário automático: quem orienta é o veterinário dele.
"""
import json
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from ovelhas import FUSO, d, data_ok, dia, fmt_data, hoje, idade_meses, idade_txt, num, texto

BASE = Path(__file__).parent
DADOS = Path(os.environ.get("TAFONA_DADOS", "/dados"))
DB = DADOS / "bovinos.db"

router = APIRouter()

GESTACAO_DIAS = 283          # parto previsto = IA + 283 (parâmetro da planilha)
IDADE_MATRIZ_MESES = 24      # fêmea conta como matriz a partir daqui
ALERTA_PARTO_DIAS = 30       # parto chegando
DIAG_DIAS = 104              # prazo padrão do diagnóstico depois da inseminação (03/10 → 15/01); ajustável no app
AVISO_DIAG_ANTES = 7         # o aviso aparece só 7 dias antes da data do diagnóstico
SITUACOES = ["ativo", "vendido", "descartado", "morto", "transferido"]
TIPOS_MOV = ["Venda", "Descarte", "Morte", "Transferência", "Compra", "Entrada"]
SAIDA_POR_TIPO = {"Venda": "vendido", "Descarte": "descartado", "Morte": "morto", "Transferência": "transferido"}
TIPOS_SANIDADE = ["Vacina", "Vermífugo", "Carrapaticida/mosca", "Vitamina/mineral", "Exame", "Outro"]
RACAS = ["Angus", "Wagyu", "Brangus", "Braford", "Hereford", "Nelore", "Charolês", "Senepol", "Simental", "Limousin",
         "Devon", "Brahman", "Gir", "Guzerá", "Tabapuã", "Girolando", "Holandês"]


# ---------------------------------------------------------------- banco
def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def criar_banco():
    DADOS.mkdir(parents=True, exist_ok=True)
    with closing(db()) as con, con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS touros (            -- banco de sêmen (touros de fora do rebanho)
                id        INTEGER PRIMARY KEY,
                codigo    TEXT NOT NULL UNIQUE,            -- T001…
                nome      TEXT,
                raca      TEXT,                            -- composição JSON {"Angus": 1}
                obs       TEXT,
                criado_em TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS animais (
                id         INTEGER PRIMARY KEY,
                brinco     TEXT NOT NULL UNIQUE,
                sexo       TEXT NOT NULL CHECK (sexo IN ('F','M')),
                nascimento TEXT,
                mae_id     INTEGER REFERENCES animais(id),
                pai_animal_id INTEGER REFERENCES animais(id),   -- touro da fazenda
                pai_touro_id  INTEGER REFERENCES touros(id),    -- sêmen
                raca       TEXT,                            -- composição JSON; NULL = desconhecida
                origem     TEXT NOT NULL DEFAULT 'nascido',
                entrada    TEXT,
                situacao   TEXT NOT NULL DEFAULT 'ativo',
                saida      TEXT,
                obs        TEXT,
                criado_em  TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS ias (               -- inseminações (IA / IATF)
                id         INTEGER PRIMARY KEY,
                vaca_id    INTEGER NOT NULL REFERENCES animais(id) ON DELETE CASCADE,
                data       TEXT NOT NULL,
                touro_id   INTEGER REFERENCES touros(id),
                touro_animal_id INTEGER REFERENCES animais(id),
                diag       TEXT,                            -- prenhe | vazia | NULL (aguardando)
                diag_data  TEXT,
                obs        TEXT,
                criado_em  TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS partos (
                id         INTEGER PRIMARY KEY,
                vaca_id    INTEGER NOT NULL REFERENCES animais(id) ON DELETE CASCADE,
                ia_id      INTEGER REFERENCES ias(id) ON DELETE SET NULL,
                data       TEXT NOT NULL,
                bezerro_id INTEGER REFERENCES animais(id) ON DELETE SET NULL,
                obs        TEXT,
                criado_em  TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS movimentos (
                id        INTEGER PRIMARY KEY,
                animal_id INTEGER NOT NULL REFERENCES animais(id) ON DELETE CASCADE,
                data      TEXT NOT NULL,
                tipo      TEXT NOT NULL,
                destino   TEXT,
                valor     REAL,
                obs       TEXT,
                criado_em TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS sanidade (
                id        INTEGER PRIMARY KEY,
                animal_id INTEGER NOT NULL REFERENCES animais(id) ON DELETE CASCADE,
                data      TEXT NOT NULL,
                tipo      TEXT NOT NULL,
                produto   TEXT,
                dose      TEXT,
                proxima   TEXT,
                obs       TEXT,
                grupo     TEXT,
                criado_em TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS avisos_estado (
                chave      TEXT PRIMARY KEY,
                feito_em   TEXT,
                adiado_ate TEXT
            );
            CREATE TABLE IF NOT EXISTS config (chave TEXT PRIMARY KEY, valor TEXT);
            CREATE INDEX IF NOT EXISTS ix_ias_vaca ON ias(vaca_id, data);
            CREATE INDEX IF NOT EXISTS ix_san_animal ON sanidade(animal_id, tipo, data);
            """
        )
        importar_planilha(con)


# ---------------------------------------------------------------- raça por composição
SIMBOLOS = {Fraction(1, 2): "½", Fraction(1, 4): "¼", Fraction(3, 4): "¾", Fraction(1, 8): "⅛", Fraction(3, 8): "⅜",
            Fraction(5, 8): "⅝", Fraction(7, 8): "⅞"}


def raca_ok(v):
    """{"Angus": 0.5, "Wagyu": 0.5} (ou texto JSON) -> dict normalizado, somando 1. Vazio -> None."""
    if v in (None, "", {}):
        return None
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return {v.strip(): 1.0} if v.strip() else None
    out = {}
    for k, f in (v or {}).items():
        k = str(k).strip()[:30]
        f = num(f, 0)
        if k and f > 0:
            out[k] = out.get(k, 0) + f
    tot = sum(out.values())
    if not tot:
        return None
    return {k: round(f / tot, 6) for k, f in out.items()}


def raca_txt(r):
    """{"Angus": .5, "Wagyu": .5} -> '½ Angus ½ Wagyu'; {"Wagyu": 1} -> 'Wagyu'; None -> 'raça desconhecida'."""
    r = raca_ok(r)
    if not r:
        return "raça desconhecida"
    if len(r) == 1:
        k = next(iter(r))
        return "raça desconhecida" if k == "?" else k
    partes = []
    for k, f in sorted(r.items(), key=lambda x: (x[0] == "?", -x[1], x[0])):
        fr = Fraction(f).limit_denominator(64)
        s = SIMBOLOS.get(fr, f"{fr.numerator}/{fr.denominator}")
        partes.append(f"{s} {'desconhecida' if k == '?' else k}")
    return " ".join(partes)


def raca_filho(mae, pai):
    """Média das composições; lado desconhecido entra como '?'."""
    m = raca_ok(mae) or {"?": 1.0}
    p = raca_ok(pai) or {"?": 1.0}
    if m == {"?": 1.0} and p == {"?": 1.0}:
        return None
    out = {}
    for comp in (m, p):
        for k, f in comp.items():
            out[k] = out.get(k, 0) + f / 2
    return raca_ok(out)


def _raca_json(r):
    r = raca_ok(r)
    return json.dumps(r, ensure_ascii=False) if r else None


# ---------------------------------------------------------------- genealogia e parentesco
def _pais(con):
    """Grafo com animais ('A12') e touros de sêmen ('T3'): {chave: (pai, mae)}."""
    g = {}
    for r in con.execute("SELECT id, mae_id, pai_animal_id, pai_touro_id FROM animais"):
        pai = f"A{r['pai_animal_id']}" if r["pai_animal_id"] else (f"T{r['pai_touro_id']}" if r["pai_touro_id"] else None)
        g[f"A{r['id']}"] = (pai, f"A{r['mae_id']}" if r["mae_id"] else None)
    return g


def _ancestrais(g, k, ger=6):
    out = {}

    def sobe(x, p):
        if x is None or p > ger:
            return
        out.setdefault(x, []).append(p)
        a, b = g.get(x, (None, None))
        sobe(a, p + 1)
        sobe(b, p + 1)

    sobe(k, 0)
    return out


def parentesco(g, a, b):
    if a == b:
        return 1.0
    xa, xb = _ancestrais(g, a), _ancestrais(g, b)
    r = sum(0.5 ** (i + j) for c in set(xa) & set(xb) for i in xa[c] for j in xb[c])
    return min(r, 1.0)


def classificar(r):
    if r >= 0.2:
        return "bloqueado", "Parente próximo (pai/filha, irmãos, meio-irmãos ou avô/neta): não inseminar com este touro"
    if r >= 0.1:
        return "atencao", "Parentesco (primos): evitar se houver outro touro"
    if r > 0:
        return "ok", "Parentesco distante"
    return "ok", "Sem parentesco conhecido"


# ---------------------------------------------------------------- consultas
def _touros(con):
    return {r["id"]: dict(r) for r in con.execute("SELECT * FROM touros")}


def _nome_touro(t):
    return f"{t['codigo']}" + (f" · {t['nome']}" if t.get("nome") else "")


def _status_repro(con, aid):
    ia = con.execute("SELECT * FROM ias WHERE vaca_id=? ORDER BY data DESC, id DESC LIMIT 1", (aid,)).fetchone()
    if not ia:
        return None, None
    if con.execute("SELECT 1 FROM partos WHERE ia_id=?", (ia["id"],)).fetchone():
        return "pariu", ia
    if ia["diag"] == "prenhe":
        return "prenhe", ia
    if ia["diag"] == "vazia":
        return "vazia", ia
    return "aguardando", ia


def _animal_dict(con, r, touros, brincos):
    a = dict(r)
    a["raca"] = raca_ok(a["raca"])
    a["raca_txt"] = raca_txt(a["raca"])
    a["idade"] = idade_txt(a["nascimento"])
    a["idade_meses"] = idade_meses(a["nascimento"])
    a["mae_brinco"] = brincos.get(a["mae_id"])
    if a["pai_touro_id"]:
        a["pai_txt"] = _nome_touro(touros[a["pai_touro_id"]]) if a["pai_touro_id"] in touros else "?"
    elif a["pai_animal_id"]:
        a["pai_txt"] = brincos.get(a["pai_animal_id"])
    else:
        a["pai_txt"] = None
    a["categoria"] = categoria(a)
    if a["sexo"] == "F":
        st, ia = _status_repro(con, a["id"])
        a["repro"] = st
        a["ultima_ia"] = ia["data"] if ia else None
        a["parto_previsto"] = (d(ia["data"]) + timedelta(days=GESTACAO_DIAS)).isoformat() if ia and st in ("prenhe", "aguardando") else None
    a["filhos"] = con.execute("SELECT COUNT(*) FROM animais WHERE mae_id=? OR pai_animal_id=?", (a["id"], a["id"])).fetchone()[0]
    return a


def categoria(a):
    m = a.get("idade_meses")
    if a["sexo"] == "F":
        if m is None:
            return "vaca"
        if m < 12:
            return "bezerra"
        return "vaca" if m >= IDADE_MATRIZ_MESES else "novilha"
    if m is None:
        return "macho"
    if m < 12:
        return "bezerro"
    return "garrote" if m < 24 else "macho"


def _lista(con, todos=True):
    touros = _touros(con)
    brincos = {r["id"]: r["brinco"] for r in con.execute("SELECT id, brinco FROM animais")}
    q = "SELECT * FROM animais" + ("" if todos else " WHERE situacao='ativo'") + \
        " ORDER BY situacao='ativo' DESC, (CAST(brinco AS INTEGER) = 0), CAST(brinco AS INTEGER), brinco"
    return [_animal_dict(con, r, touros, brincos) for r in con.execute(q)]


def _animal(con, aid):
    r = con.execute("SELECT * FROM animais WHERE id=?", (aid,)).fetchone()
    if not r:
        raise HTTPException(404, "animal não encontrado")
    return r


@router.get("/api/bovinos/animais")
def animais(todos: int = 1):
    with closing(db()) as con:
        return {"animais": _lista(con, bool(todos)), "racas": RACAS, "touros": _lista_touros(con)}


@router.get("/api/bovinos/animais/{aid}")
def ficha(aid: int):
    with closing(db()) as con:
        touros = _touros(con)
        brincos = {r["id"]: r["brinco"] for r in con.execute("SELECT id, brinco FROM animais")}
        a = _animal_dict(con, _animal(con, aid), touros, brincos)
        g = _pais(con)

        def nome(k):
            if not k:
                return None
            return brincos.get(int(k[1:])) if k[0] == "A" else (_nome_touro(touros[int(k[1:])]) if int(k[1:]) in touros else None)

        def pm(k):
            return g.get(k, (None, None)) if k else (None, None)

        eu = f"A{aid}"
        pai, mae = pm(eu)
        avp, avop = pm(pai)
        avm, avom = pm(mae)
        a["genealogia"] = {
            "pai": nome(pai), "mae": nome(mae),
            "avo_paterno": nome(avp), "avo_paterna": nome(avop), "avo_materno": nome(avm), "avo_materna": nome(avom),
            "bisavos": [nome(x) for k in (avp, avop, avm, avom) for x in pm(k)],
        }
        a["ias"] = [{**dict(r), "touro": _nome_touro(touros[r["touro_id"]]) if r["touro_id"] in touros else brincos.get(r["touro_animal_id"]),
                     "parto_previsto": (d(r["data"]) + timedelta(days=GESTACAO_DIAS)).isoformat(),
                     "parto": (lambda p: dict(p) if p else None)(con.execute("SELECT p.data, b.brinco AS bezerro FROM partos p LEFT JOIN animais b ON b.id=p.bezerro_id WHERE p.ia_id=?", (r["id"],)).fetchone())}
                    for r in con.execute("SELECT * FROM ias WHERE vaca_id=? ORDER BY data DESC", (aid,))]
        a["filhos_lista"] = [dict(r) for r in con.execute(
            "SELECT id, brinco, sexo, nascimento FROM animais WHERE mae_id=? OR pai_animal_id=? ORDER BY nascimento", (aid, aid))]
        a["sanidade"] = [dict(r) for r in con.execute("SELECT * FROM sanidade WHERE animal_id=? ORDER BY data DESC", (aid,))]
        a["movimentos"] = [dict(r) for r in con.execute("SELECT * FROM movimentos WHERE animal_id=? ORDER BY data DESC", (aid,))]
        return a


@router.post("/api/bovinos/animais")
async def salvar_animal(req: Request):
    """Cria ou altera. pai = 'T<id>' (sêmen) | 'A<id>' (touro da fazenda) | ''. raca = {...} | null; raca_auto = calcula pelos pais."""
    b = await req.json()
    brinco = texto(b.get("brinco"), 20)
    if not brinco:
        raise HTTPException(400, "informe o brinco")
    sexo = b.get("sexo")
    if sexo not in ("F", "M"):
        raise HTTPException(400, "escolha fêmea ou macho")
    pai = str(b.get("pai") or "")
    pai_touro = int(pai[1:]) if pai.startswith("T") else None
    pai_animal = int(pai[1:]) if pai.startswith("A") else None
    mae = int(b["mae_id"]) if b.get("mae_id") else None
    with closing(db()) as con, con:
        aid = int(b["id"]) if b.get("id") else None
        dup = con.execute("SELECT id FROM animais WHERE brinco=? AND id IS NOT ?", (brinco, aid)).fetchone()
        if dup:
            raise HTTPException(400, f"já existe um animal com o brinco {brinco}")
        if aid and (mae == aid or pai_animal == aid):
            raise HTTPException(400, "o animal não pode ser pai ou mãe dele mesmo")
        raca = raca_ok(b.get("raca"))
        if b.get("raca_auto"):
            rm = con.execute("SELECT raca FROM animais WHERE id=?", (mae,)).fetchone() if mae else None
            if pai_touro:
                rp = con.execute("SELECT raca FROM touros WHERE id=?", (pai_touro,)).fetchone()
            elif pai_animal:
                rp = con.execute("SELECT raca FROM animais WHERE id=?", (pai_animal,)).fetchone()
            else:
                rp = None
            raca = raca_filho(rm[0] if rm else None, rp[0] if rp else None)
        campos = {"brinco": brinco, "sexo": sexo, "nascimento": data_ok(b.get("nascimento"), False), "mae_id": mae,
                  "pai_animal_id": pai_animal, "pai_touro_id": pai_touro, "raca": _raca_json(raca),
                  "origem": b.get("origem") if b.get("origem") in ("nascido", "comprado", "transferido", "outra") else "nascido",
                  "entrada": data_ok(b.get("entrada"), False), "obs": texto(b.get("obs"), 500)}
        if aid:
            _animal(con, aid)
            con.execute("UPDATE animais SET " + ", ".join(f"{k}=?" for k in campos) + " WHERE id=?", (*campos.values(), aid))
        else:
            cur = con.execute("INSERT INTO animais (" + ", ".join(campos) + ") VALUES (" + ",".join("?" * len(campos)) + ")",
                              tuple(campos.values()))
            aid = cur.lastrowid
        return {"id": aid}


@router.delete("/api/bovinos/animais/{aid}")
def excluir_animal(aid: int):
    with closing(db()) as con, con:
        _animal(con, aid)
        con.execute("UPDATE animais SET mae_id=NULL WHERE mae_id=?", (aid,))
        con.execute("UPDATE animais SET pai_animal_id=NULL WHERE pai_animal_id=?", (aid,))
        con.execute("UPDATE ias SET touro_animal_id=NULL WHERE touro_animal_id=?", (aid,))
        con.execute("DELETE FROM animais WHERE id=?", (aid,))
        return {"ok": True}


@router.post("/api/bovinos/animais/{aid}/movimento")
async def movimento(aid: int, req: Request):
    """Venda, descarte, morte, transferência (tiram do rebanho) ou compra/entrada."""
    b = await req.json()
    tipo = b.get("tipo")
    if tipo not in TIPOS_MOV:
        raise HTTPException(400, "escolha o tipo")
    data = data_ok(b.get("data"))
    with closing(db()) as con, con:
        _animal(con, aid)
        con.execute("INSERT INTO movimentos (animal_id, data, tipo, destino, valor, obs) VALUES (?,?,?,?,?,?)",
                    (aid, data, tipo, texto(b.get("destino"), 80), num(b.get("valor"), 0) or None, texto(b.get("obs"), 300)))
        if tipo in SAIDA_POR_TIPO:
            con.execute("UPDATE animais SET situacao=?, saida=? WHERE id=?", (SAIDA_POR_TIPO[tipo], data, aid))
        elif b.get("voltar"):
            con.execute("UPDATE animais SET situacao='ativo', saida=NULL WHERE id=?", (aid,))
        return {"ok": True}


@router.delete("/api/bovinos/movimentos/{mid}")
def excluir_movimento(mid: int):
    with closing(db()) as con, con:
        m = con.execute("SELECT * FROM movimentos WHERE id=?", (mid,)).fetchone()
        if not m:
            raise HTTPException(404)
        con.execute("DELETE FROM movimentos WHERE id=?", (mid,))
        if m["tipo"] in SAIDA_POR_TIPO:
            ainda = con.execute("SELECT tipo, data FROM movimentos WHERE animal_id=? AND tipo IN ('Venda','Descarte','Morte','Transferência') ORDER BY data DESC LIMIT 1",
                                (m["animal_id"],)).fetchone()
            if ainda:
                con.execute("UPDATE animais SET situacao=?, saida=? WHERE id=?", (SAIDA_POR_TIPO[ainda["tipo"]], ainda["data"], m["animal_id"]))
            else:
                con.execute("UPDATE animais SET situacao='ativo', saida=NULL WHERE id=?", (m["animal_id"],))
        return {"ok": True}


# ---------------------------------------------------------------- banco de sêmen
def _lista_touros(con):
    out = []
    for r in con.execute("SELECT * FROM touros ORDER BY codigo"):
        t = dict(r)
        t["raca"] = raca_ok(t["raca"])
        t["raca_txt"] = raca_txt(t["raca"])
        t["doses"] = con.execute("SELECT COUNT(*) FROM ias WHERE touro_id=?", (t["id"],)).fetchone()[0]
        t["filhos"] = con.execute("SELECT COUNT(*) FROM animais WHERE pai_touro_id=?", (t["id"],)).fetchone()[0]
        t["prenhes"] = con.execute("SELECT COUNT(*) FROM ias WHERE touro_id=? AND diag='prenhe'", (t["id"],)).fetchone()[0]
        t["diagnosticadas"] = con.execute("SELECT COUNT(*) FROM ias WHERE touro_id=? AND diag IS NOT NULL", (t["id"],)).fetchone()[0]
        out.append(t)
    return out


@router.get("/api/bovinos/touros")
def touros():
    with closing(db()) as con:
        return {"touros": _lista_touros(con), "racas": RACAS}


@router.post("/api/bovinos/touros")
async def salvar_touro(req: Request):
    b = await req.json()
    with closing(db()) as con, con:
        tid = int(b["id"]) if b.get("id") else None
        codigo = texto(b.get("codigo"), 20)
        if not codigo:
            n = con.execute("SELECT COUNT(*) FROM touros").fetchone()[0] + 1
            while con.execute("SELECT 1 FROM touros WHERE codigo=?", (f"T{n:03d}",)).fetchone():
                n += 1
            codigo = f"T{n:03d}"
        if con.execute("SELECT 1 FROM touros WHERE codigo=? AND id IS NOT ?", (codigo, tid)).fetchone():
            raise HTTPException(400, f"já existe o touro {codigo}")
        vals = (codigo, texto(b.get("nome"), 60), _raca_json(b.get("raca")), texto(b.get("obs"), 300))
        if tid:
            con.execute("UPDATE touros SET codigo=?, nome=?, raca=?, obs=? WHERE id=?", (*vals, tid))
        else:
            tid = con.execute("INSERT INTO touros (codigo, nome, raca, obs) VALUES (?,?,?,?)", vals).lastrowid
        return {"id": tid, "touros": _lista_touros(con)}


@router.delete("/api/bovinos/touros/{tid}")
def excluir_touro(tid: int):
    with closing(db()) as con, con:
        usado = con.execute("SELECT (SELECT COUNT(*) FROM ias WHERE touro_id=?) + (SELECT COUNT(*) FROM animais WHERE pai_touro_id=?)",
                            (tid, tid)).fetchone()[0]
        if usado:
            raise HTTPException(400, "esse touro tem inseminações ou filhos registrados: não dá para apagar")
        con.execute("DELETE FROM touros WHERE id=?", (tid,))
        return {"touros": _lista_touros(con)}


# ---------------------------------------------------------------- inseminação
@router.get("/api/bovinos/cruzamento")
def cruzamento(touro: str):
    """touro = 'T<id>' ou 'A<id>'. Para cada fêmea ativa: parentesco com o touro e a raça do bezerro."""
    with closing(db()) as con:
        g = _pais(con)
        if touro.startswith("T"):
            t = con.execute("SELECT raca FROM touros WHERE id=?", (int(touro[1:]),)).fetchone()
        else:
            t = con.execute("SELECT raca FROM animais WHERE id=?", (int(touro[1:]),)).fetchone()
        if not t:
            raise HTTPException(404, "touro não encontrado")
        out = []
        for a in _lista(con, todos=False):
            if a["sexo"] != "F":
                continue
            r = parentesco(g, f"A{a['id']}", touro)
            nivel, txt = classificar(r)
            out.append({"id": a["id"], "brinco": a["brinco"], "categoria": a["categoria"], "idade": a["idade"], "repro": a.get("repro"),
                        "raca_txt": a["raca_txt"], "nivel": nivel, "parentesco": txt if r > 0 else "",
                        "bezerro": raca_txt(raca_filho(a["raca"], t[0]))})
        return {"femeas": out}


def _ias(con):
    touros = _touros(con)
    brincos = {r["id"]: r["brinco"] for r in con.execute("SELECT id, brinco FROM animais")}
    out = []
    for r in con.execute("SELECT * FROM ias ORDER BY data DESC, id"):
        x = dict(r)
        x["vaca"] = brincos.get(r["vaca_id"])
        x["touro"] = _nome_touro(touros[r["touro_id"]]) if r["touro_id"] in touros else (brincos.get(r["touro_animal_id"]) or "?")
        x["touro_key"] = f"T{r['touro_id']}" if r["touro_id"] else f"A{r['touro_animal_id']}"
        x["parto_previsto"] = (d(r["data"]) + timedelta(days=GESTACAO_DIAS)).isoformat()
        p = con.execute("SELECT p.id, p.data, b.brinco AS bezerro FROM partos p LEFT JOIN animais b ON b.id=p.bezerro_id WHERE p.ia_id=?",
                        (r["id"],)).fetchone()
        x["parto"] = dict(p) if p else None
        out.append(x)
    return out


@router.get("/api/bovinos/reproducao")
def reproducao():
    with closing(db()) as con:
        ias = _ias(con)
        dd = dias_diag(con)
        grupos = {}
        for x in ias:   # um cartão por lote de inseminação: mesma data
            g = grupos.setdefault(x["data"], {"data": x["data"], "parto_previsto": x["parto_previsto"],
                                              "diag_previsto": (d(x["data"]) + timedelta(days=dd)).isoformat(), "ias": []})
            g["ias"].append(x)
        return {"lotes": list(grupos.values()), "gestacao": GESTACAO_DIAS, "dias_diag": dd, "touros": _lista_touros(con)}


def dias_diag(con):
    r = con.execute("SELECT valor FROM config WHERE chave='dias_diag'").fetchone()
    try:
        return int(r["valor"]) if r else DIAG_DIAS
    except (TypeError, ValueError):
        return DIAG_DIAS


@router.post("/api/bovinos/dias-diag")
def set_dias_diag(b: dict):
    try:
        n = int(b.get("dias"))
    except (TypeError, ValueError):
        raise HTTPException(400, "Informe os dias")
    if not 20 <= n <= 200:
        raise HTTPException(400, "Entre 20 e 200 dias")
    with closing(db()) as con, con:
        con.execute("INSERT INTO config (chave, valor) VALUES ('dias_diag', ?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (str(n),))
    return {"ok": True, "dias_diag": n}


@router.post("/api/bovinos/ias")
async def salvar_ias(req: Request):
    """{"data", "touro": "T3", "vacas": [ids], "obs"} — uma inseminação por vaca (IATF em lote)."""
    b = await req.json()
    vacas = [int(x) for x in b.get("vacas", [])]
    if not vacas:
        raise HTTPException(400, "escolha pelo menos uma vaca")
    touro = str(b.get("touro") or "")
    if not touro[:1] in ("T", "A"):
        raise HTTPException(400, "escolha o touro")
    data = data_ok(b.get("data"))
    with closing(db()) as con, con:
        for v in vacas:
            a = _animal(con, v)
            if a["sexo"] != "F":
                raise HTTPException(400, f"{a['brinco']} não é fêmea")
            if con.execute("SELECT 1 FROM ias WHERE vaca_id=? AND data=?", (v, data)).fetchone():
                continue
            con.execute("INSERT INTO ias (vaca_id, data, touro_id, touro_animal_id, obs) VALUES (?,?,?,?,?)",
                        (v, data, int(touro[1:]) if touro[0] == "T" else None, int(touro[1:]) if touro[0] == "A" else None,
                         texto(b.get("obs"), 300)))
        return {"ok": True}


@router.post("/api/bovinos/ias/diagnostico")
async def diagnostico(req: Request):
    """{"data": "...", "itens": [{"id": ia_id, "diag": "prenhe"|"vazia"|null}]}"""
    b = await req.json()
    data = data_ok(b.get("data"))
    with closing(db()) as con, con:
        for it in b.get("itens", []):
            dg = it.get("diag") if it.get("diag") in ("prenhe", "vazia") else None
            con.execute("UPDATE ias SET diag=?, diag_data=? WHERE id=?", (dg, data if dg else None, int(it["id"])))
        return {"ok": True}


@router.delete("/api/bovinos/ias/{iid}")
def excluir_ia(iid: int):
    with closing(db()) as con, con:
        if con.execute("SELECT 1 FROM partos WHERE ia_id=?", (iid,)).fetchone():
            raise HTTPException(400, "essa inseminação já tem parto registrado: apague o parto antes")
        con.execute("DELETE FROM ias WHERE id=?", (iid,))
        return {"ok": True}


@router.post("/api/bovinos/partos")
async def salvar_parto(req: Request):
    """{"vaca_id", "data", "bezerro": {"brinco", "sexo"} | null (natimorto/sem bezerro), "obs"}.
    Pai = touro da última inseminação da vaca antes do parto. Raça do bezerro = média de vaca e touro."""
    b = await req.json()
    data = data_ok(b.get("data"))
    vaca_id = int(b.get("vaca_id") or 0)
    with closing(db()) as con, con:
        vaca = _animal(con, vaca_id)
        ia = con.execute("SELECT * FROM ias WHERE vaca_id=? AND data<=? AND data>=? ORDER BY data DESC LIMIT 1",
                         (vaca_id, data, (d(data) - timedelta(days=340)).isoformat())).fetchone()
        bez = b.get("bezerro") or {}
        bid = None
        if bez.get("brinco"):
            brinco = texto(bez["brinco"], 20)
            if con.execute("SELECT 1 FROM animais WHERE brinco=?", (brinco,)).fetchone():
                raise HTTPException(400, f"já existe um animal com o brinco {brinco}")
            if bez.get("sexo") not in ("F", "M"):
                raise HTTPException(400, "escolha o sexo do bezerro")
            rp = None
            if ia and ia["touro_id"]:
                rp = con.execute("SELECT raca FROM touros WHERE id=?", (ia["touro_id"],)).fetchone()[0]
            elif ia and ia["touro_animal_id"]:
                rp = con.execute("SELECT raca FROM animais WHERE id=?", (ia["touro_animal_id"],)).fetchone()[0]
            bid = con.execute(
                "INSERT INTO animais (brinco, sexo, nascimento, mae_id, pai_touro_id, pai_animal_id, raca, origem, entrada) VALUES (?,?,?,?,?,?,?,?,?)",
                (brinco, bez["sexo"], data, vaca_id, ia["touro_id"] if ia else None, ia["touro_animal_id"] if ia else None,
                 _raca_json(raca_filho(vaca["raca"], rp)), "nascido", data)).lastrowid
        if ia and ia["diag"] is None:
            con.execute("UPDATE ias SET diag='prenhe', diag_data=? WHERE id=?", (data, ia["id"]))
        con.execute("INSERT INTO partos (vaca_id, ia_id, data, bezerro_id, obs) VALUES (?,?,?,?,?)",
                    (vaca_id, ia["id"] if ia else None, data, bid, texto(b.get("obs"), 300)))
        return {"ok": True, "bezerro_id": bid, "sem_ia": ia is None}


@router.delete("/api/bovinos/partos/{pid}")
def excluir_parto(pid: int):
    with closing(db()) as con, con:
        p = con.execute("SELECT * FROM partos WHERE id=?", (pid,)).fetchone()
        if not p:
            raise HTTPException(404)
        con.execute("DELETE FROM partos WHERE id=?", (pid,))
        if p["bezerro_id"]:
            con.execute("DELETE FROM animais WHERE id=?", (p["bezerro_id"],))
        return {"ok": True}


# ---------------------------------------------------------------- sanidade (só o que o Mau cadastra)
@router.get("/api/bovinos/sanidade")
def sanidade():
    with closing(db()) as con:
        rows = con.execute("""SELECT s.*, a.brinco FROM sanidade s JOIN animais a ON a.id=s.animal_id
                              ORDER BY s.data DESC, s.id DESC LIMIT 2000""")
        return {"sanidade": [dict(r) for r in rows], "tipos": TIPOS_SANIDADE}


@router.post("/api/bovinos/sanidade")
async def salvar_sanidade(req: Request):
    b = await req.json()
    ids = [int(x) for x in b.get("animais", [])]
    if not ids:
        raise HTTPException(400, "escolha pelo menos um animal")
    tipo = texto(b.get("tipo"), 40) or "Outro"
    data = data_ok(b.get("data"))
    proxima = (d(data) + timedelta(days=int(b["repete_dias"]))).isoformat() if b.get("repete_dias") else None
    grupo = datetime.now().strftime("%Y%m%d%H%M%S%f")
    with closing(db()) as con, con:
        for aid in ids:
            _animal(con, aid)
            con.execute("INSERT INTO sanidade (animal_id, data, tipo, produto, dose, proxima, obs, grupo) VALUES (?,?,?,?,?,?,?,?)",
                        (aid, data, tipo, texto(b.get("produto"), 80), texto(b.get("dose"), 40), proxima, texto(b.get("obs"), 300), grupo))
        return {"ok": True, "aplicados": len(ids)}


@router.delete("/api/bovinos/sanidade/grupo/{grupo}")
def excluir_aplicacao(grupo: str):
    with closing(db()) as con, con:
        n = con.execute("DELETE FROM sanidade WHERE grupo=?", (grupo,)).rowcount
        if not n:
            raise HTTPException(404)
        return {"ok": True}


# ---------------------------------------------------------------- avisos
def _aviso(lista, chave, nivel, texto_, acao=None, rotulo=None, ref=None):
    lista.append({"chave": chave, "nivel": nivel, "texto": texto_, "acao": acao, "rotulo": rotulo, "ref": ref, "esp": "bovinos"})


def _alertas(con, todos=False):
    av = []
    hj = dia()
    ias = [x for x in _ias(con) if not x["parto"]]
    ativos = {r["id"] for r in con.execute("SELECT id FROM animais WHERE situacao='ativo'")}
    ias = [x for x in ias if x["vaca_id"] in ativos]
    # --- diagnóstico de prenhez: um aviso por lote (data da inseminação)
    # só aparece a partir de 7 dias antes da data do diagnóstico (inseminação + prazo)
    dd = dias_diag(con)
    por_data = {}
    for x in ias:
        if x["diag"] is None and (d(x["data"]) + timedelta(days=dd) - hj).days <= AVISO_DIAG_ANTES:
            por_data.setdefault(x["data"], []).append(x)
    for data, lst in sorted(por_data.items()):
        quando = d(data) + timedelta(days=dd)
        falta = (quando - hj).days
        txt = (f"Diagnóstico de prenhez {'hoje' if falta == 0 else ('em ' if falta > 0 else 'desde ') + fmt_data(quando.isoformat())}: "
               f"{len(lst)} vaca(s) inseminada(s) em {fmt_data(data)}")
        _aviso(av, f"diag:{data}", "medio" if falta <= 0 else "baixo", txt, "diagnostico", "Lançar diagnóstico", data)
    # --- parto chegando (prenhes sem parto), por data prevista
    por_parto = {}
    for x in ias:
        if x["diag"] == "prenhe":
            falta = (d(x["parto_previsto"]) - hj).days
            if falta <= ALERTA_PARTO_DIAS:
                por_parto.setdefault(x["parto_previsto"], []).append(x)
    for prev, lst in sorted(por_parto.items()):
        falta = (d(prev) - hj).days
        quem = ", ".join(sorted((x["vaca"] for x in lst), key=lambda b: (not str(b).isdigit(), b)))
        if falta >= 0:
            _aviso(av, f"parto:{prev}", "medio", f"Partos previstos para {fmt_data(prev)} (em {falta} dias): {quem}", "parto", "Registrar parto", prev)
        else:
            _aviso(av, f"parto:{prev}", "alto" if -falta > 20 else "medio",
                   f"Passou da data prevista ({fmt_data(prev)}) sem parto registrado: {quem}", "parto", "Registrar parto", prev)
    # --- repetições de sanidade cadastradas pelo Mau: 7 dias antes, um aviso por aplicação
    n_ativos = len(ativos)
    grupos = {}
    for r in con.execute("""SELECT s.animal_id, a.brinco, s.tipo, s.produto, s.proxima FROM sanidade s JOIN animais a ON a.id=s.animal_id
                            WHERE a.situacao='ativo' AND s.proxima IS NOT NULL
                              AND s.data = (SELECT MAX(data) FROM sanidade WHERE animal_id=s.animal_id AND tipo=s.tipo)"""):
        g = grupos.setdefault((r["tipo"], r["proxima"]), {"ids": [], "brincos": [], "produto": r["produto"]})
        g["ids"].append(r["animal_id"])
        g["brincos"].append(r["brinco"])
    for (tipo, prox), g in sorted(grupos.items(), key=lambda x: x[0][1]):
        falta = (d(prox) - hj).days
        if falta > 7:
            continue
        quem = f"rebanho todo ({len(g['ids'])})" if len(g["ids"]) == n_ativos and n_ativos > 1 else \
            ", ".join(sorted(g["brincos"], key=lambda b: (not str(b).isdigit(), int(b) if str(b).isdigit() else 0, b)))
        nome = tipo + (f" ({g['produto']})" if g["produto"] else "")
        quando = f"vencido há {-falta} dia(s)" if falta < 0 else ("vence hoje" if falta == 0 else f"em {falta} dia(s), {fmt_data(prox)}")
        a = {"chave": f"san:{tipo}:{prox}", "nivel": "alto" if falta < -15 else "medio", "texto": f"{nome}: {quem}, {quando}",
             "acao": "sanidade", "rotulo": f"Aplicar {tipo.lower()}", "ref": tipo, "animais": g["ids"], "produto": g["produto"], "esp": "bovinos"}
        av.append(a)
    if not todos:
        estado = {r["chave"]: r for r in con.execute("SELECT * FROM avisos_estado")}
        hjs = hj.isoformat()
        av = [a for a in av if not (a["chave"] in estado and (estado[a["chave"]]["feito_em"] or (estado[a["chave"]]["adiado_ate"] or "") > hjs))]
    ordem = {"alto": 0, "medio": 1, "baixo": 2}
    av.sort(key=lambda a: ordem[a["nivel"]])
    return av


def alertas_importantes():
    """Para o resumo diário no celular (junto com os das ovelhas)."""
    with closing(db()) as con:
        return [a for a in _alertas(con) if a["nivel"] in ("alto", "medio")]


@router.get("/api/bovinos/avisos")
def avisos():
    with closing(db()) as con:
        av = _alertas(con)
        return {"avisos": av, "pendentes": sum(1 for a in av if a["nivel"] in ("alto", "medio"))}


@router.post("/api/bovinos/avisos/estado")
async def estado_aviso(req: Request):
    b = await req.json()
    chave = texto(b.get("chave"), 120)
    if not chave:
        raise HTTPException(400, "aviso sem chave")
    with closing(db()) as con, con:
        if b.get("acao") == "feito":
            con.execute("INSERT INTO avisos_estado (chave, feito_em) VALUES (?,?) ON CONFLICT(chave) DO UPDATE SET feito_em=excluded.feito_em",
                        (chave, hoje()))
        elif b.get("acao") == "adiar":
            ate = (dia() + timedelta(days=max(1, min(60, int(b.get("dias", 7)))))).isoformat()
            con.execute("INSERT INTO avisos_estado (chave, adiado_ate) VALUES (?,?) ON CONFLICT(chave) DO UPDATE SET adiado_ate=excluded.adiado_ate",
                        (chave, ate))
        else:
            raise HTTPException(400, "ação inválida")
        av = _alertas(con)
        return {"avisos": av, "pendentes": sum(1 for a in av if a["nivel"] in ("alto", "medio"))}


# ---------------------------------------------------------------- painel
@router.get("/api/bovinos/painel")
def painel():
    with closing(db()) as con:
        ativos = _lista(con, todos=False)
        cont = {"total": len(ativos)}
        for a in ativos:
            cont[a["categoria"]] = cont.get(a["categoria"], 0) + 1
        prenhes = sum(1 for a in ativos if a.get("repro") == "prenhe")
        aguard = sum(1 for a in ativos if a.get("repro") == "aguardando")
        # próximos partos: prenhes confirmadas e inseminadas ainda sem diagnóstico (a confirmar)
        partos = {}
        for a in ativos:
            if a.get("repro") in ("prenhe", "aguardando") and a.get("parto_previsto"):
                p = partos.setdefault(a["parto_previsto"], {"data": a["parto_previsto"], "n": 0, "confirmadas": 0})
                p["n"] += 1
                p["confirmadas"] += a["repro"] == "prenhe"
        av = _alertas(con)
        return {"contagem": cont, "prenhes": prenhes, "aguardando": aguard,
                "partos": [partos[k] for k in sorted(partos)],
                "proximas": _proximas(con),
                "avisos": av, "pendentes": sum(1 for a in av if a["nivel"] in ("alto", "medio"))}


def _proximas(con):
    """Tarefas agendadas que ainda não viraram aviso: diagnóstico (toque) e repetições de sanidade."""
    hj = dia()
    out = []
    dd = dias_diag(con)
    lotes = {}
    for x in _ias(con):
        if x["diag"] is None and not x["parto"]:
            lotes[x["data"]] = lotes.get(x["data"], 0) + 1
    for data, n in lotes.items():
        quando = d(data) + timedelta(days=dd)
        if (quando - hj).days > AVISO_DIAG_ANTES:
            out.append({"data": quando.isoformat(), "texto": f"Diagnóstico de prenhez (toque): {n} vaca(s) inseminada(s) em {fmt_data(data)}"})
    grupos = {}
    for r in con.execute("""SELECT s.tipo, s.produto, s.proxima FROM sanidade s JOIN animais a ON a.id=s.animal_id
                            WHERE a.situacao='ativo' AND s.proxima IS NOT NULL
                              AND s.data = (SELECT MAX(data) FROM sanidade WHERE animal_id=s.animal_id AND tipo=s.tipo)"""):
        if (d(r["proxima"]) - hj).days > 7:
            g = grupos.setdefault((r["tipo"], r["proxima"]), {"n": 0, "produto": r["produto"]})
            g["n"] += 1
    for (tipo, prox), g in grupos.items():
        out.append({"data": prox, "texto": f"{tipo}{' (' + g['produto'] + ')' if g['produto'] else ''}: {g['n']} animal(is)"})
    return sorted(out, key=lambda x: x["data"])


# ---------------------------------------------------------------- importação da planilha (uma vez, banco vazio)
def importar_planilha(con):
    if con.execute("SELECT 1 FROM config WHERE chave='planilha_importada'").fetchone():
        return
    arq = BASE / "bovinos_inicial.json"
    if not con.execute("SELECT 1 FROM animais LIMIT 1").fetchone() and arq.exists():
        dados = json.loads(arq.read_text(encoding="utf-8"))
        tid = {}
        for t in dados["touros"]:
            tid[t["codigo"]] = con.execute("INSERT INTO touros (codigo, nome, raca, obs) VALUES (?,?,?,?)",
                                           (t["codigo"], t.get("nome"), _raca_json(t.get("raca")), t.get("obs"))).lastrowid
        aid = {}
        for a in dados["animais"]:
            aid[a["brinco"]] = con.execute(
                "INSERT INTO animais (brinco, sexo, nascimento, raca, origem, entrada, situacao, saida, obs) VALUES (?,?,?,?,?,?,?,?,?)",
                (a["brinco"], a["sexo"], a.get("nascimento"), _raca_json(a.get("raca")), a["origem"], a.get("entrada"),
                 a.get("situacao", "ativo"), a.get("saida"), a.get("obs"))).lastrowid
        for a in dados["animais"]:
            pai = a.get("pai")
            con.execute("UPDATE animais SET mae_id=?, pai_touro_id=?, pai_animal_id=? WHERE id=?",
                        (aid.get(a.get("mae")), tid.get(pai), aid.get(pai) if pai not in tid else None, aid[a["brinco"]]))
        iid = {}
        for i in dados["ias"]:
            iid[(i["vaca"], i["data"])] = con.execute(
                "INSERT INTO ias (vaca_id, data, touro_id, diag, diag_data, obs) VALUES (?,?,?,?,?,?)",
                (aid[i["vaca"]], i["data"], tid.get(i["touro"]), i.get("diag"), i.get("diag_data"), i.get("obs"))).lastrowid
        for p in dados["partos"]:
            con.execute("INSERT INTO partos (vaca_id, ia_id, data, bezerro_id) VALUES (?,?,?,?)",
                        (aid[p["vaca"]], iid.get((p["vaca"], p["ia"])), p["data"], aid.get(p["bezerro"])))
        for m in dados.get("movimentos", []):
            con.execute("INSERT INTO movimentos (animal_id, data, tipo, destino, valor, obs) VALUES (?,?,?,?,?,?)",
                        (aid[m["animal"]], m["data"], m["tipo"], m.get("destino"), m.get("valor"), m.get("obs")))
    con.execute("INSERT INTO config (chave, valor) VALUES ('planilha_importada', ?)", (hoje(),))
