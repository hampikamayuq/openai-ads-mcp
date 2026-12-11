# OpenAI Ads MCP — Clínica QARA

Servidor MCP com cobertura completa da Advertiser API do OpenAI Ads
(`api.ads.openai.com/v1`). Mesmo padrão do Research MCP e Kommo MCP:
FastMCP, streamable HTTP stateless, deploy no Render.

## 41 ferramentas

| Área | Ferramentas |
|---|---|
| Conta | `ads_conta`, `ads_conta_ativar`, `ads_conta_pausar`, `ads_conta_atualizar_marca` |
| Campanhas | listar, obter, criar, atualizar, ativar, pausar, arquivar + `ads_insights_campanha` |
| Grupos | listar, obter, criar, atualizar, ativar, pausar, arquivar + `ads_insights_grupo` |
| Anúncios | listar, obter, criar, atualizar, ativar, pausar, arquivar + `ads_insights_anuncio` |
| Insights | `ads_insights_conta` (grão configurável), `ads_insights_conversoes` |
| Assets/Geo | `ads_upload_imagem`, `ads_buscar_geo` |
| Públicos | listar, obter, criar, arquivar |
| Conversões | `ads_criar_pixel`, `ads_criar_chave_conversao`, `ads_listar_eventos_conversao`, `ads_criar_evento_conversao` |
| Escape hatch | `ads_requisicao_raw` (Bulk API, Product Feeds, endpoints futuros) |

Valores monetários em BRL nas ferramentas (conversão automática para micros).
Datas de insights em `YYYY-MM-DD`, fuso `America/Sao_Paulo`.

## Chave da API

⚠️ A chave é a do **Ads Manager** (ads.openai.com → Settings → API key),
NÃO a da platform.openai.com — são sistemas diferentes e as chaves não são
intercambiáveis.

## Deploy no Render

1. Repo novo (ex.: `hampikamayuq/openai-ads-mcp`), push destes arquivos.
2. Render → New → Web Service → conectar o repo.
   - Build: `pip install -r requirements.txt`
   - Start: `python server.py`
3. Environment → adicionar `OPENAI_ADS_API_KEY` com a chave do Ads Manager.
   (A env var `PORT` o Render injeta sozinho.)
4. URL do MCP: `https://<seu-servico>.onrender.com/mcp`

## Conectar no Claude

Claude.ai → Settings → Connectors → Add custom connector → colar a URL `/mcp`.

## Teste rápido pós-deploy

Pedir ao Claude: "chama ads_conta" — deve retornar os metadados da conta
QARA com `review.status`. Depois `ads_listar_campanhas` deve mostrar a
campanha criada no painel.

## Notas

- **Criações nascem pausadas por padrão** (`status='paused'`) — revisar e
  ativar explicitamente evita gasto acidental.
- `ads_criar_anuncio` usa `payload_extra` flexível porque o schema do
  criativo (`spec`) varia por tipo de conta; se der 400, o corpo do erro
  lista os campos esperados.
- Rate limits: 600 req/min por endpoint, 1.200 req/min total. 429 de
  billing = adicionar créditos (conta pré-paga), não retry.
- Conversões (pixel/CAPI) podem exigir habilitação da OpenAI (403/404).
- Plano free do Render hiberna após inatividade; primeira chamada do dia
  pode demorar ~30s (cold start), igual ao Research MCP.


## Token de acesso

O servidor só responde a quem manda o token definido em `MCP_HTTP_TOKEN`
(mínimo 32 caracteres, gere com `openssl rand -hex 32`). Sem ele, não sobe.

- Header: `Authorization: Bearer <token>`
- Ou na URL, para conectores que só aceitam URL (conector personalizado do claude.ai): `https://<host>/mcp?key=<token>`
- `/health` responde sem token, para o healthcheck.
- `MCP_ALLOWED_HOSTS` (opcional): hosts aceitos, separados por vírgula. Também passa a checar o header Origin; teste os conectores antes de ligar.
- O log de acesso do uvicorn fica desligado para o token da URL não ir para o log.
