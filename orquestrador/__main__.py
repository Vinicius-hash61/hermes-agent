"""CLI: python -m orquestrador "pergunta" [--modo llm+regras|so_llm|so_regras]   |   python -m orquestrador --verificar-log"""
import argparse
import sys

from .auditoria import verificar_cadeia
from .nucleo import RAIZ, Orquestrador


def main() -> int:
    ap = argparse.ArgumentParser(prog="orquestrador", description="Orquestrador de agentes: documentos tributarios (P1) + dados de vendas (P2) + acoes com aprovacao.")
    ap.add_argument("pergunta", nargs="?")
    ap.add_argument("--modo", default="llm+regras", choices=["llm+regras", "so_llm", "so_regras"])
    ap.add_argument("--verificar-log", action="store_true", help="verifica a integridade do log de auditoria")
    a = ap.parse_args()
    if a.verificar_log:
        ok, n, ruim = verificar_cadeia(RAIZ / "logs" / "auditoria.jsonl")
        print(f"log {'ÍNTEGRO' if ok else 'ADULTERADO (primeiro registro inválido: ' + str(ruim) + ')'}: {n} registros verificados")
        return 0 if ok else 1
    if not a.pergunta:
        ap.error("informe a pergunta")
    r = Orquestrador(modo_plano=a.modo).perguntar(a.pergunta)
    print(r.texto)
    print(f"\nPlano ({r.plano.origem}): {[(p.agente, p.pergunta) for p in r.plano.passos]}")
    if r.alertas:
        print("Alertas:", r.alertas)
    print(f"Sessão {r.sessao} registrada na auditoria ({r.segundos}s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
