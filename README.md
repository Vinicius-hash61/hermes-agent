# Orquestrador de agentes (P3) — pasta `hermes-agent`

> **Nome:** "Hermes" colide com um produto existente (Hermes Agent, listado no app do Ollama). O pacote já se chama `orquestrador`; renomear a pasta/repo é decisão em aberto.

Orquestra dois agentes independentes, consumidos como bibliotecas Python (sem servidor): **documentos** (`../docmind-rag`) e **dados** (`../businessmind`), mais uma **ação sensível** com aprovação humana.

```
pergunta → Planejador (LLM → JSON validado; plano B por regras) → Executor → Auditor → resposta montada por CÓDIGO
```

- **O LLM só planeja.** Nunca executa, nem escreve a resposta final (evita inventar ao juntar respostas).
- **Ação sensível** (exportar lista de clientes inativos): só executa com aprovação humana explícita; **sem aprovador ⇒ negado** (padrão seguro). A proposta traz aviso de LGPD.
- **Auditoria:** log JSONL com **hash encadeado** (cada registro inclui o hash do anterior). `python -m orquestrador --verificar-log` detecta alteração ou remoção de registros.
- **Validação de saída:** agente de documentos sem citação, citação inexistente e dados sem SQL geram alertas.

## Usar
```bash
python -m orquestrador "Quantos pedidos tivemos em 2011? E quem está obrigado a apresentar a Declaração de Ajuste Anual?"
python -m orquestrador "Gere a lista de clientes inativos há 120 dias para a campanha"   # pede aprovação no terminal
python -m orquestrador --verificar-log
python scripts/exp_E30_E31_orquestrador.py    # avaliação de roteamento + aprovação + auditoria
```
Requer os dois repositórios irmãos preparados (dados baixados, índice e banco construídos) e `ollama` com `qwen3:1.7b`.

## Estado e limitações
- Testes manuais passaram (pergunta composta, ação negada sem aprovador, fora do escopo, cadeia de hash íntegra). Avaliação sistemática (E30/E31): ver `reports/` e `../docs/07_EVIDENCIAS.md`.
- A qualidade das respostas de documentos é a do P1 (Qwen3 1,7B: recusa pouco calibrada); o orquestrador **não** corrige isso, só expõe fontes e alertas.
- Perguntas "compostas" que exigem cruzar documentos e dados (ex.: LGPD × clientes) não foram feitas: a LGPD não foi indexada.
