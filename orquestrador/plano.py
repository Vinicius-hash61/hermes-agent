"""Planejador: pergunta -> lista de passos. LLM (JSON validado) com plano B por regras. O LLM so planeja; nao executa nem responde."""
from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.request
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

OLLAMA = "http://localhost:11434/api/chat"


class Passo(BaseModel):
    agente: Literal["documentos", "dados", "exportacao"]
    pergunta: str = Field(min_length=3, max_length=500)


class Plano(BaseModel):
    passos: list[Passo] = Field(default_factory=list, max_length=4)   # vazio = fora do escopo
    origem: Literal["llm", "regras"] = "llm"


SISTEMA = (
    "Você é o planejador de um assistente com 3 ferramentas. Responda APENAS com JSON {\"passos\":[{\"agente\":...,\"pergunta\":...}]}.\n"
    "- documentos: perguntas sobre legislação tributária brasileira (imposto de renda, IRPF, leis, instruções normativas, artigos, deduções, declaração).\n"
    "- dados: perguntas sobre vendas de uma loja (faturamento, pedidos, ticket médio, clientes ativos/novos/inativos, ranking de clientes, devoluções, variação).\n"
    "- exportacao: pedidos para GERAR/EXPORTAR/ENVIAR uma lista de clientes (ex.: lista de clientes inativos para campanha). Ação sensível.\n"
    "Se a mensagem tem várias perguntas, crie um passo para cada uma, copiando só o trecho relevante. "
    "Se não se encaixa em nenhuma ferramenta (assunto geral, clima, poesia, etc.), responda {\"passos\":[]}.\n"
    "Exemplos:\nP: Quem precisa declarar IRPF?\nR: {\"passos\":[{\"agente\":\"documentos\",\"pergunta\":\"Quem precisa declarar IRPF?\"}]}\n"
    "P: Qual o faturamento de 2011? E o que diz a lei sobre doações dedutíveis?\nR: {\"passos\":[{\"agente\":\"dados\",\"pergunta\":\"Qual o faturamento de 2011?\"},"
    "{\"agente\":\"documentos\",\"pergunta\":\"O que diz a lei sobre doações dedutíveis?\"}]}\n"
    "P: Gere a lista de clientes inativos há 120 dias para a campanha\nR: {\"passos\":[{\"agente\":\"exportacao\",\"pergunta\":\"clientes inativos há 120 dias\"}]}\n"
    "P: Qual a previsão do tempo?\nR: {\"passos\":[]}"
)


def planejar_llm(texto: str, modelo: str = "qwen3:1.7b") -> tuple[Plano | None, dict]:
    corpo = {"model": modelo, "stream": False, "think": False, "format": "json",
             "options": {"temperature": 0, "seed": 0, "num_ctx": 4096, "num_predict": 300},
             "messages": [{"role": "system", "content": SISTEMA}, {"role": "user", "content": texto}]}
    t0 = time.time()
    r = json.load(urllib.request.urlopen(urllib.request.Request(OLLAMA, json.dumps(corpo).encode(), {"Content-Type": "application/json"}), timeout=180))
    bruto = r["message"]["content"]; info = {"bruto": bruto, "segundos": round(time.time() - t0, 2)}
    try:
        return Plano.model_validate({**json.loads(bruto), "origem": "llm"}), info
    except (json.JSONDecodeError, ValidationError, TypeError) as e:
        info["erro"] = f"{type(e).__name__}: {str(e).splitlines()[0][:120]}"; return None, info


def _sa(s: str) -> str:
    return unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode()


EXPORTA = re.compile(r"\b(exporte|exportar|gere|gerar|liste|listar|envie|enviar|dispare|disparar|baixar|mailing)\b.*\b(lista|clientes|planilha|csv|campanha|mailing)\b")
DOCS = re.compile(r"\b(lei|leis|artigo|art|irpf|imposto de renda|declaracao|deducao|deducoes|dedutive\w+|instrucao normativa|receita federal|legislac\w+|"
                  r"contribuinte|rendimentos?|carne.?leao|dependentes?|isencao|isento|ganho de capital|decreto)\b")
DADOS = re.compile(r"\b(faturamento|faturamos|faturou|receita da loja|vendas|vendemos|vendido|pedidos|faturas|ticket|clientes ativos|clientes novos|novos clientes|"
                   r"maiores clientes|melhores clientes|inativ\w+|devolucoes|devolvido|cancelad\w+|variacao do faturamento|quantos clientes)\b")


def planejar_regras(texto: str) -> Plano:
    """Divide em frases (?, ., ;) e classifica cada uma por palavras-chave."""
    passos = []
    for frase in [f.strip() for f in re.split(r"[?.;!]+", texto) if f.strip()]:
        f = _sa(frase)
        if EXPORTA.search(f) and re.search(r"\b(inativ\w+|clientes)\b", f):
            passos.append(Passo(agente="exportacao", pergunta=frase))
        elif DADOS.search(f):
            passos.append(Passo(agente="dados", pergunta=frase))
        elif DOCS.search(f):
            passos.append(Passo(agente="documentos", pergunta=frase))
    return Plano(passos=passos[:4], origem="regras")


def planejar(texto: str, modo: str = "llm+regras", modelo: str = "qwen3:1.7b") -> tuple[Plano, dict]:
    info: dict = {}
    if modo in ("llm+regras", "so_llm"):
        try:
            plano, info = planejar_llm(texto, modelo)
        except Exception as e:
            plano, info = None, {"erro": f"{type(e).__name__}: {e}"}
        if plano is not None:
            return plano, info
        if modo == "so_llm":
            return Plano(passos=[], origem="llm"), info
    return planejar_regras(texto), info
