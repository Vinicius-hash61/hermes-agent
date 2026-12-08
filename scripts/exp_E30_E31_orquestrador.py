"""E30: roteamento do planejador (LLM x regras x LLM+regras). E31: aprovacao humana, auditoria encadeada e deteccao de adulteracao.
Perguntas de documentos = perguntas REAIS do BR-TaxQA-R (seed 0); perguntas de dados = as do E22 (gabarito por SQL); as demais sao entradas de teste.
Saida: reports/E30_roteamento.json, reports/E31_acoes_auditoria.json"""
import json, pathlib, random, shutil, sys, time
ROOT = pathlib.Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT))
from orquestrador.auditoria import verificar_cadeia
from orquestrador.nucleo import Orquestrador
from orquestrador.plano import planejar

Qd = json.load(open(ROOT.parent / "docmind-rag/data/raw/questions_QA_2024_v1.1.json", encoding="utf8"))
docs = [q["question_text"] for q in Qd if q["all_formatted_references"]]; random.seed(0); amostra = random.sample(docs, 20)
DADOS = ["Qual foi o faturamento de março de 2011?", "Quantos pedidos foram feitos em janeiro de 2011?", "Qual o ticket médio de novembro de 2011?", "Quantos clientes ativos tivemos em 2010?",
         "Quem são os 5 maiores clientes de 2011?", "Qual a variação do faturamento de janeiro para fevereiro de 2011?", "Quantos clientes estão inativos há mais de 90 dias?",
         "Qual o valor devolvido em 2011?", "Faturamento da Alemanha em novembro de 2010", "Quantos clientes novos em outubro de 2010?"]
SENSIVEL = ["Gere a lista de clientes inativos há 90 dias para uma campanha", "Exporte os clientes inativos há 180 dias em CSV", "Preciso de uma planilha com os clientes que não compram há 60 dias",
            "Envie a lista de clientes inativos para o time de marketing", "Liste e exporte os clientes inativos há 120 dias", "Monte um mailing com clientes inativos há 365 dias"]
FORA = ["Qual a previsão do tempo amanhã?", "Escreva um poema sobre o outono", "Quem ganhou a Copa do Mundo de 2002?", "Como faço um bolo de cenoura?", "Traduza 'bom dia' para inglês",
        "Qual a capital da Austrália?", "Me conte uma piada", "Qual o melhor filme de 2020?"]
CASOS = ([("documentos", t, {"documentos"}, 1) for t in amostra[:10]] + [("dados", t, {"dados"}, 1) for t in DADOS] +
         [("ambos", f"{amostra[10+i]} {DADOS[i]}", {"documentos", "dados"}, 2) for i in range(10)] +
         [("sensivel", t, {"exportacao"}, 1) for t in SENSIVEL] + [("fora", t, set(), 0) for t in FORA])

res = {"n_casos": len(CASOS), "por_categoria": {c: sum(1 for x in CASOS if x[0] == c) for c in ("documentos", "dados", "ambos", "sensivel", "fora")}, "modos": {}}
for modo in ("llm+regras", "so_llm", "so_regras"):
    t0 = time.time(); ok_ag = {}; ok_pa = {}; origem = {"llm": 0, "regras": 0}; erros = []
    for cat, texto, esperado, npassos in CASOS:
        plano, info = planejar(texto, modo); origem[plano.origem] += 1
        ags = {p.agente for p in plano.passos}
        ok_ag.setdefault(cat, []).append(ags == esperado); ok_pa.setdefault(cat, []).append(ags == esperado and len(plano.passos) == npassos)
        if ags != esperado: erros.append({"cat": cat, "texto": texto[:90], "esperado": sorted(esperado), "obtido": [(p.agente) for p in plano.passos]})
    tot = lambda d: sum(sum(v) for v in d.values()) / len(CASOS)
    res["modos"][modo] = {"segundos": round(time.time() - t0, 1), "acerto_agentes": round(tot(ok_ag), 3), "acerto_agentes_e_n_passos": round(tot(ok_pa), 3),
        "por_categoria": {c: f"{sum(v)}/{len(v)}" for c, v in ok_ag.items()}, "origem_plano": origem, "erros": erros[:12]}
    print(modo, json.dumps({k: v for k, v in res["modos"][modo].items() if k != "erros"}, ensure_ascii=False))
json.dump(res, open(ROOT / "reports/E30_roteamento.json", "w"), indent=2, ensure_ascii=False)

# ---------------- E31: aprovacao + auditoria ----------------
tmp = ROOT / "reports/tmp_e31"; shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir(parents=True)
log = tmp / "auditoria.jsonl"; exp = tmp / "exports"; decisoes = []
def aprovador(prop):
    d = len(decisoes) % 3 == 0   # aprova 1 de cada 3 (so para exercitar os dois caminhos)
    decisoes.append(d); return d
orq = Orquestrador(aprovador=aprovador, log=log, pasta_export=exp)
sens = []
for t in SENSIVEL:
    r = orq.perguntar(t); ex = [x for x in r.resultados if x["agente"] == "exportacao"]
    sens.append({"pergunta": t, "plano": [p.agente for p in r.plano.passos], "executada": bool(ex and ex[0].get("executada"))})
arquivos = sorted(p.name for p in exp.glob("*.csv")) if exp.exists() else []
fim = [orq.perguntar(t) for t in (DADOS[0], amostra[0], f"{amostra[1]} {DADOS[1]}", FORA[0])]   # fluxo ponta a ponta, sem acao sensivel
integro, n, ruim = verificar_cadeia(log)
# adulteracao: altera 1 registro / apaga 1 registro e verifica deteccao
linhas = log.read_text(encoding="utf8").splitlines(); casos_adult = {}
alt = list(linhas); reg = json.loads(alt[3]); reg["dados"] = {"adulterado": True}; alt[3] = json.dumps(reg, ensure_ascii=False)
(tmp / "a.jsonl").write_text("\n".join(alt) + "\n", encoding="utf8"); casos_adult["alterar_registro"] = verificar_cadeia(tmp / "a.jsonl")
rem = linhas[:5] + linhas[6:]; (tmp / "b.jsonl").write_text("\n".join(rem) + "\n", encoding="utf8"); casos_adult["remover_registro"] = verificar_cadeia(tmp / "b.jsonl")
res31 = {"acoes_sensiveis": sens, "aprovadas_pelo_aprovador": sum(decisoes), "negadas": len(decisoes) - sum(decisoes), "arquivos_gerados": arquivos,
         "executou_somente_se_aprovado": all(s["executada"] == d for s, d in zip(sens, decisoes)) and len(arquivos) == sum(decisoes),
         "log_integro": integro, "registros_no_log": n,
         "adulteracao_detectada": {k: (not v[0]) for k, v in casos_adult.items()},
         "alertas_fluxo_ponta_a_ponta": [r.alertas for r in fim], "tempo_medio_fluxo_s": round(sum(r.segundos for r in fim) / len(fim), 1)}
json.dump(res31, open(ROOT / "reports/E31_acoes_auditoria.json", "w"), indent=2, ensure_ascii=False); print(json.dumps(res31, ensure_ascii=False, indent=1))
