"""Log de auditoria append-only com encadeamento de hash (cada registro inclui o hash do anterior)."""
from __future__ import annotations

import hashlib
import json
import pathlib
import time
import uuid

GENESIS = "0" * 64


def _hash(prev: str, corpo: dict) -> str:
    return hashlib.sha256((prev + json.dumps(corpo, sort_keys=True, ensure_ascii=False, default=str)).encode("utf8")).hexdigest()


class Auditoria:
    def __init__(self, caminho: pathlib.Path):
        self.caminho = pathlib.Path(caminho)
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        self._prev = GENESIS
        if self.caminho.exists() and self.caminho.stat().st_size:
            ultimo = self.caminho.read_text(encoding="utf8").strip().splitlines()[-1]
            self._prev = json.loads(ultimo)["hash"]

    def registrar(self, sessao: str, evento: str, dados: dict) -> dict:
        corpo = {"id": uuid.uuid4().hex[:12], "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "sessao": sessao, "evento": evento, "dados": dados}
        reg = {**corpo, "prev": self._prev, "hash": _hash(self._prev, corpo)}
        with open(self.caminho, "a", encoding="utf8") as f:
            f.write(json.dumps(reg, ensure_ascii=False, default=str) + "\n")
        self._prev = reg["hash"]
        return reg


def verificar_cadeia(caminho: pathlib.Path) -> tuple[bool, int, str | None]:
    """Retorna (integra, n_registros, id_do_primeiro_registro_invalido)."""
    prev, n = GENESIS, 0
    for linha in pathlib.Path(caminho).read_text(encoding="utf8").splitlines():
        reg = json.loads(linha)
        corpo = {k: reg[k] for k in ("id", "ts", "sessao", "evento", "dados")}
        if reg["prev"] != prev or reg["hash"] != _hash(prev, json.loads(json.dumps(corpo, default=str))):
            return False, n, reg["id"]
        prev, n = reg["hash"], n + 1
    return True, n, None
