"""Orquestrador: planejar -> executar passos (agentes P1/P2 como bibliotecas) -> auditar -> aprovar acoes sensiveis -> validar -> montar resposta.

Regras: (1) o LLM so planeja; (2) acao sensivel (exportar lista de clientes) so executa com aprovacao humana explicita
(sem aprovador ou resposta != sim => NEGADO); (3) tudo vai para o log encadeado; (4) a resposta final e montada por codigo, sem LLM.
"""
from __future__ import annotations

import csv
import pathlib
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

RAIZ = pathlib.Path(__file__).resolve().parent.parent
for irmao in ("docmind-rag", "businessmind"):          # P1 e P2 sao repositorios independentes, consumidos como pacotes
    sys.path.insert(0, str(RAIZ.parent / irmao))

from .auditoria import Auditoria
from .plano import Plano, planejar

Aprovador = Callable[[dict], bool]
AVISO_LGPD = "dados pseudonimizados (apenas Customer ID); usar a lista para marketing exige base legal/consentimento (LGPD, art. 7º e 8º)"


@dataclass
class RespostaFinal:
    sessao: str
    pergunta: str
    plano: Plano
    resultados: list[dict] = field(default_factory=list)
    alertas: list[str] = field(default_factory=list)
    texto: str = ""
    segundos: float = 0.0


def aprovador_terminal(proposta: dict) -> bool:
    """Aprovacao interativa. Sem terminal (stdin nao interativo) => NEGA."""
    if not sys.stdin or not sys.stdin.isatty():
        return False
    print("\n--- APROVAÇÃO NECESSÁRIA ---")
    for k, v in proposta.items():
        print(f"  {k}: {v}")
    return input("Aprovar esta ação? [s/N] ").strip().lower() in ("s", "sim", "y", "yes")


class Orquestrador:
    def __init__(self, modelo: str = "qwen3:1.7b", modo_plano: str = "llm+regras", aprovador: Aprovador | None = None,
                 log: pathlib.Path | None = None, pasta_export: pathlib.Path | None = None):
        self.modelo, self.modo_plano = modelo, modo_plano
        self.aprovador = aprovador or aprovador_terminal
        self.auditoria = Auditoria(log or RAIZ / "logs" / "auditoria.jsonl")
        self.pasta_export = pathlib.Path(pasta_export or RAIZ / "exports")
        self._idx = None
        self._dados = None

    # ---------- ferramentas (agentes) ----------
    def _ferramenta_documentos(self, pergunta: str) -> dict:
        from docmind.generate import responder
        from docmind.search import Indice
        if self._idx is None:
            self._idx = Indice()
        trechos = self._idx.buscar(pergunta, k=5)
        r = responder(pergunta, trechos, modelo=self.modelo)
        return {"agente": "documentos", "texto": r.texto, "recusou": r.recusou, "citacoes_invalidas": r.citacoes_invalidas,
                "fontes": [{"n": n, "doc": trechos[n - 1].doc.removesuffix(".txt"), "artigo": trechos[n - 1].artigo} for n in r.citacoes]}

    def _bm(self):
        if self._dados is None:
            from bmind.api import BusinessMind
            self._dados = BusinessMind(modelo=self.modelo, modo="llm+regras", explicar=False)
        return self._dados

    def _ferramenta_dados(self, pergunta: str) -> dict:
        r = self._bm().perguntar(pergunta)
        return {"agente": "dados", "texto": r.explicacao, "recusa": r.recusa.codigo if r.recusa else None, "sql": r.sql,
                "parametros": r.parametros, "criterios": r.criterios, "resultado": r.resultado, "origem_interpretacao": r.origem}

    def _acao_exportacao(self, pergunta: str, sessao: str) -> dict:
        dias = int(m.group(1)) if (m := re.search(r"(\d+)\s*dias", pergunta)) else 90
        bm = self._bm()
        clientes = bm.listar_inativos(dias)
        destino = self.pasta_export / f"inativos_{dias}d_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}.csv"
        proposta = {"acao": "exportar_csv", "descricao": f"lista de clientes inativos há mais de {dias} dias (ref. {bm.referencia})", "n_clientes": len(clientes),
                    "campos": ["cliente_id", "pais", "ultima_compra"], "destino": str(destino), "aviso": AVISO_LGPD}
        self.auditoria.registrar(sessao, "aprovacao_solicitada", proposta)
        try:
            aprovado = bool(self.aprovador(proposta))
        except Exception:
            aprovado = False
        self.auditoria.registrar(sessao, "aprovacao_decisao", {"aprovado": aprovado, "acao": proposta["acao"]})
        if not aprovado:
            return {"agente": "exportacao", "executada": False, "texto": f"Exportação de {len(clientes)} clientes NÃO executada (aprovação negada ou indisponível).", "proposta": proposta}
        self.pasta_export.mkdir(parents=True, exist_ok=True)
        with open(destino, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=proposta["campos"]); w.writeheader(); w.writerows(clientes)
        return {"agente": "exportacao", "executada": True, "texto": f"Exportação executada: {len(clientes)} clientes em {destino}.", "proposta": proposta}

    # ---------- fluxo ----------
    def perguntar(self, texto: str) -> RespostaFinal:
        t0 = time.time(); sessao = uuid.uuid4().hex[:8]
        self.auditoria.registrar(sessao, "pergunta", {"texto": texto})
        plano, info = planejar(texto, self.modo_plano, self.modelo)
        self.auditoria.registrar(sessao, "plano", {"passos": [p.model_dump() for p in plano.passos], "origem": plano.origem, "info": info})
        r = RespostaFinal(sessao, texto, plano)
        if not plano.passos:
            r.alertas.append("fora_do_escopo")
            r.texto = "Não consigo ajudar com isso: só atendo perguntas sobre legislação tributária (IRPF), dados de vendas e exportação de listas de clientes."
        for i, p in enumerate(plano.passos, 1):
            self.auditoria.registrar(sessao, "passo_inicio", {"n": i, **p.model_dump()})
            try:
                res = {"exportacao": lambda: self._acao_exportacao(p.pergunta, sessao), "documentos": lambda: self._ferramenta_documentos(p.pergunta),
                       "dados": lambda: self._ferramenta_dados(p.pergunta)}[p.agente]()
            except Exception as e:
                res = {"agente": p.agente, "texto": f"Falha ao executar o agente: {type(e).__name__}", "erro": str(e)[:200]}
                r.alertas.append(f"falha_{p.agente}")
            r.alertas += self._validar(res)
            self.auditoria.registrar(sessao, "passo_fim", {"n": i, "agente": p.agente, "resumo": {k: v for k, v in res.items() if k in ("texto", "recusou", "recusa", "sql", "executada", "fontes", "erro")}})
            r.resultados.append({"passo": i, "pergunta": p.pergunta, **res})
        if plano.passos:
            r.texto = "\n\n".join(f"Passo {x['passo']} · {x['agente']} · {x['pergunta']}\n{x['texto']}" + ("".join(f"\n  fonte: {f['doc']}, art. {f['artigo']}" for f in x.get("fontes", [])) if x["agente"] == "documentos" else "")
                                  for x in r.resultados)
        r.segundos = round(time.time() - t0, 2)
        self.auditoria.registrar(sessao, "resposta", {"texto": r.texto[:2000], "alertas": r.alertas, "segundos": r.segundos})
        return r

    @staticmethod
    def _validar(res: dict) -> list[str]:
        """Auditor: checagens deterministicas da saida de cada agente."""
        a = []
        if res.get("agente") == "documentos":
            if res.get("citacoes_invalidas"):
                a.append("citacao_inexistente")
            if not res.get("recusou") and not res.get("fontes"):
                a.append("documentos_sem_citacao")
        if res.get("agente") == "dados" and not res.get("recusa") and not res.get("sql"):
            a.append("dados_sem_sql")
        return a
