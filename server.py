"""
OpenAI Ads MCP Server — Clínica QARA
Cobertura completa da Advertiser API (api.ads.openai.com/v1)

Padrão: FastMCP + streamable HTTP stateless (mesmo do Research MCP / Kommo MCP)
Chave: variável de ambiente OPENAI_ADS_API_KEY (emitida em ads.openai.com > Settings)
"""

import json
import os
from typing import Any, Optional

import httpx
from mcp.server.fastmcp import FastMCP

API_BASE = "https://api.ads.openai.com/v1"
API_KEY = os.environ.get("OPENAI_ADS_API_KEY", "")

mcp = FastMCP(
    "openai-ads",
    stateless_http=True,
    host="0.0.0.0",
    port=int(os.environ.get("PORT", 8000)),
)


# ---------------------------------------------------------------- infra

def _headers() -> dict:
    if not API_KEY:
        raise RuntimeError(
            "OPENAI_ADS_API_KEY não configurada. Gere a chave em "
            "ads.openai.com > Settings e defina como variável de ambiente."
        )
    return {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}


def _req(
    method: str,
    path: str,
    params: Optional[dict] = None,
    body: Optional[dict] = None,
) -> str:
    """Chamada HTTP à Ads API com tratamento de erro acionável."""
    try:
        with httpx.Client(timeout=30) as client:
            r = client.request(
                method,
                f"{API_BASE}{path}",
                headers=_headers(),
                params={k: v for k, v in (params or {}).items() if v is not None},
                json=body,
            )
        if r.status_code == 401:
            return json.dumps({
                "erro": "401 Unauthorized",
                "dica": "Chave inválida ou revogada. Confirme OPENAI_ADS_API_KEY "
                        "(deve ser a chave do Ads Manager, não a da platform.openai.com).",
            }, ensure_ascii=False)
        if r.status_code == 403:
            return json.dumps({
                "erro": "403 Forbidden",
                "dica": "Operação não habilitada para esta conta (ex.: brand update, "
                        "conversões). Pode exigir habilitação pela OpenAI.",
            }, ensure_ascii=False)
        if r.status_code == 404:
            return json.dumps({
                "erro": "404 Not Found",
                "path": path,
                "dica": "Verifique o ID do recurso ou se o endpoint está habilitado "
                        "para a conta.",
            }, ensure_ascii=False)
        if r.status_code == 429:
            return json.dumps({
                "erro": "429 Rate limit",
                "dica": "Limites: 600 req/min por endpoint, 1200 req/min total. "
                        "Se for erro de billing, adicione créditos na conta "
                        "(pré-pago) em vez de tentar novamente.",
            }, ensure_ascii=False)
        r.raise_for_status()
        return json.dumps(r.json(), ensure_ascii=False, indent=2)
    except httpx.HTTPStatusError as e:
        detail = e.response.text[:1000] if e.response is not None else str(e)
        return json.dumps(
            {"erro": f"HTTP {e.response.status_code}", "detalhe": detail},
            ensure_ascii=False,
        )
    except Exception as e:  # noqa: BLE001
        return json.dumps({"erro": str(e)}, ensure_ascii=False)


def _brl_para_micros(valor_brl: float) -> int:
    """R$ 14.00 -> 14_000_000 micros."""
    return int(round(valor_brl * 1_000_000))


# ---------------------------------------------------------------- conta

@mcp.tool()
def ads_conta() -> str:
    """Metadados da conta de anúncios: nome, URL, status, moeda, fuso e status
    de revisão de marca (a conta só veicula anúncios com review approved)."""
    return _req("GET", "/ad_account")


@mcp.tool()
def ads_conta_ativar() -> str:
    """Ativa a conta de anúncios inteira (retoma veiculação de tudo)."""
    return _req("POST", "/ad_account/activate")


@mcp.tool()
def ads_conta_pausar() -> str:
    """Pausa a conta de anúncios inteira — botão de emergência que interrompe
    toda a veiculação e gasto de uma vez."""
    return _req("POST", "/ad_account/pause")


@mcp.tool()
def ads_conta_atualizar_marca(
    name: Optional[str] = None,
    favicon_file_id: Optional[str] = None,
) -> str:
    """Atualiza nome e/ou favicon da marca e dispara nova revisão de marca.
    Requer habilitação pela OpenAI (403 se não habilitado). favicon_file_id
    vem de ads_upload_imagem (mínimo 128x128px). Pelo menos um argumento é
    obrigatório."""
    body: dict[str, Any] = {}
    if name:
        body["name"] = name
    if favicon_file_id:
        body["favicon_file_id"] = favicon_file_id
    if not body:
        return json.dumps({"erro": "Informe name e/ou favicon_file_id"}, ensure_ascii=False)
    return _req("POST", "/ad_account/brand", body=body)


# ---------------------------------------------------------------- campanhas

@mcp.tool()
def ads_listar_campanhas(
    limit: int = 50,
    after: Optional[str] = None,
    before: Optional[str] = None,
    order: str = "desc",
) -> str:
    """Lista campanhas da conta com status, orçamento, bidding e segmentação.
    Paginação por cursor: use after/before com IDs retornados. limit máx 500."""
    return _req("GET", "/campaigns", params={
        "limit": limit, "after": after, "before": before, "order": order,
    })


@mcp.tool()
def ads_obter_campanha(campaign_id: str) -> str:
    """Detalhes de uma campanha específica (status, orçamento, targeting,
    bidding_type, datas de início/fim)."""
    return _req("GET", f"/campaigns/{campaign_id}")


@mcp.tool()
def ads_criar_campanha(
    name: str,
    orcamento_total_brl: Optional[float] = None,
    orcamento_diario_brl: Optional[float] = None,
    status: str = "paused",
    bidding_type: str = "clicks",
    description: Optional[str] = None,
    start_time_unix: Optional[int] = None,
    end_time_unix: Optional[int] = None,
    paises: Optional[list[str]] = None,
    location_ids: Optional[list[str]] = None,
) -> str:
    """Cria uma campanha. Informe pelo menos um orçamento em BRL (convertido
    para micros automaticamente; mínimo R$1). bidding_type: 'clicks' ou
    'impressions'. status: 'active' ou 'paused' (recomendo criar paused e
    ativar após conferir). paises: códigos como ['BR']. location_ids: IDs de
    região/DMA obtidos via ads_buscar_geo para segmentação local.
    Sem start_time a campanha começa imediatamente ao ativar."""
    if not orcamento_total_brl and not orcamento_diario_brl:
        return json.dumps(
            {"erro": "Informe orcamento_total_brl e/ou orcamento_diario_brl"},
            ensure_ascii=False,
        )
    budget: dict[str, int] = {}
    if orcamento_total_brl:
        budget["lifetime_spend_limit_micros"] = _brl_para_micros(orcamento_total_brl)
    if orcamento_diario_brl:
        budget["daily_spend_limit_micros"] = _brl_para_micros(orcamento_diario_brl)

    body: dict[str, Any] = {
        "name": name,
        "status": status,
        "budget": budget,
        "bidding_type": bidding_type,
    }
    if description:
        body["description"] = description
    if start_time_unix:
        body["start_time"] = start_time_unix
    if end_time_unix:
        body["end_time"] = end_time_unix

    targeting: dict[str, Any] = {}
    locations: dict[str, Any] = {}
    if paises:
        locations["countries"] = paises
    if location_ids:
        locations["include"] = [{"id": i} for i in location_ids]
    if locations:
        targeting["locations"] = locations
    if targeting:
        body["targeting"] = targeting

    return _req("POST", "/campaigns", body=body)


@mcp.tool()
def ads_atualizar_campanha(
    campaign_id: str,
    name: Optional[str] = None,
    description: Optional[str] = None,
    status: Optional[str] = None,
    orcamento_total_brl: Optional[float] = None,
    orcamento_diario_brl: Optional[float] = None,
    start_time_unix: Optional[int] = None,
    end_time_unix: Optional[int] = None,
    paises: Optional[list[str]] = None,
    location_ids: Optional[list[str]] = None,
) -> str:
    """Atualiza campos de uma campanha. Só envia o que for informado.
    status: 'active', 'paused' ou 'archived'. Orçamentos em BRL."""
    body: dict[str, Any] = {}
    if name:
        body["name"] = name
    if description is not None:
        body["description"] = description
    if status:
        body["status"] = status
    budget: dict[str, int] = {}
    if orcamento_total_brl:
        budget["lifetime_spend_limit_micros"] = _brl_para_micros(orcamento_total_brl)
    if orcamento_diario_brl:
        budget["daily_spend_limit_micros"] = _brl_para_micros(orcamento_diario_brl)
    if budget:
        body["budget"] = budget
    if start_time_unix:
        body["start_time"] = start_time_unix
    if end_time_unix:
        body["end_time"] = end_time_unix
    targeting: dict[str, Any] = {}
    locations: dict[str, Any] = {}
    if paises:
        locations["countries"] = paises
    if location_ids:
        locations["include"] = [{"id": i} for i in location_ids]
    if locations:
        targeting["locations"] = locations
    if targeting:
        body["targeting"] = targeting
    if not body:
        return json.dumps({"erro": "Nenhum campo para atualizar"}, ensure_ascii=False)
    return _req("POST", f"/campaigns/{campaign_id}", body=body)


@mcp.tool()
def ads_ativar_campanha(campaign_id: str) -> str:
    """Ativa uma campanha (volta a veicular)."""
    return _req("POST", f"/campaigns/{campaign_id}/activate")


@mcp.tool()
def ads_pausar_campanha(campaign_id: str) -> str:
    """Pausa uma campanha (interrompe veiculação e gasto)."""
    return _req("POST", f"/campaigns/{campaign_id}/pause")


@mcp.tool()
def ads_arquivar_campanha(campaign_id: str) -> str:
    """Arquiva uma campanha (remoção permanente da rotação; não reversível
    pela API). Prefira pausar se houver chance de reutilizar."""
    return _req("POST", f"/campaigns/{campaign_id}/archive")


# ---------------------------------------------------------------- grupos

@mcp.tool()
def ads_listar_grupos(
    campaign_id: str,
    limit: int = 50,
    after: Optional[str] = None,
    before: Optional[str] = None,
    order: str = "desc",
) -> str:
    """Lista grupos de anúncios de uma campanha, com lance (bidding_config),
    dicas de contexto (context_hints) e status."""
    return _req("GET", "/ad_groups", params={
        "campaign_id": campaign_id, "limit": limit,
        "after": after, "before": before, "order": order,
    })


@mcp.tool()
def ads_obter_grupo(ad_group_id: str) -> str:
    """Detalhes de um grupo de anúncios (lance máximo, context_hints, status)."""
    return _req("GET", f"/ad_groups/{ad_group_id}")


@mcp.tool()
def ads_criar_grupo(
    campaign_id: str,
    name: str,
    lance_maximo_brl: float,
    billing_event_type: str = "click",
    status: str = "paused",
    context_hints: Optional[list[str]] = None,
    description: Optional[str] = None,
) -> str:
    """Cria um grupo de anúncios numa campanha. lance_maximo_brl é o CPC/CPM
    máximo em reais (ex.: 10.0 = R$10). billing_event_type: 'click' ou
    'impression'. context_hints: lista de frases que orientam em quais
    conversas do ChatGPT os anúncios aparecem — o campo mais importante;
    inclua tema + geografia (ex.: ['dermatologista em Copacabana',
    'queda de cabelo Rio de Janeiro'])."""
    body: dict[str, Any] = {
        "campaign_id": campaign_id,
        "name": name,
        "status": status,
        "bidding_config": {
            "billing_event_type": billing_event_type,
            "max_bid_micros": _brl_para_micros(lance_maximo_brl),
        },
    }
    if context_hints:
        body["context_hints"] = context_hints
    if description:
        body["description"] = description
    return _req("POST", "/ad_groups", body=body)


@mcp.tool()
def ads_atualizar_grupo(
    ad_group_id: str,
    name: Optional[str] = None,
    description: Optional[str] = None,
    status: Optional[str] = None,
    lance_maximo_brl: Optional[float] = None,
    billing_event_type: Optional[str] = None,
    context_hints: Optional[list[str]] = None,
) -> str:
    """Atualiza um grupo de anúncios. Para mudar o lance, informe
    lance_maximo_brl E billing_event_type juntos (a API exige o objeto
    bidding_config completo). context_hints substitui a lista inteira.
    status: 'active', 'paused' ou 'archived'."""
    body: dict[str, Any] = {}
    if name:
        body["name"] = name
    if description is not None:
        body["description"] = description
    if status:
        body["status"] = status
    if lance_maximo_brl is not None:
        if not billing_event_type:
            return json.dumps({
                "erro": "Para alterar o lance, informe também billing_event_type "
                        "('click' ou 'impression')."
            }, ensure_ascii=False)
        body["bidding_config"] = {
            "billing_event_type": billing_event_type,
            "max_bid_micros": _brl_para_micros(lance_maximo_brl),
        }
    if context_hints is not None:
        body["context_hints"] = context_hints
    if not body:
        return json.dumps({"erro": "Nenhum campo para atualizar"}, ensure_ascii=False)
    return _req("POST", f"/ad_groups/{ad_group_id}", body=body)


@mcp.tool()
def ads_ativar_grupo(ad_group_id: str) -> str:
    """Ativa um grupo de anúncios."""
    return _req("POST", f"/ad_groups/{ad_group_id}/activate")


@mcp.tool()
def ads_pausar_grupo(ad_group_id: str) -> str:
    """Pausa um grupo de anúncios."""
    return _req("POST", f"/ad_groups/{ad_group_id}/pause")


@mcp.tool()
def ads_arquivar_grupo(ad_group_id: str) -> str:
    """Arquiva um grupo de anúncios (permanente)."""
    return _req("POST", f"/ad_groups/{ad_group_id}/archive")


# ---------------------------------------------------------------- anúncios

@mcp.tool()
def ads_listar_anuncios(
    ad_group_id: str,
    limit: int = 50,
    after: Optional[str] = None,
    before: Optional[str] = None,
    order: str = "desc",
) -> str:
    """Lista anúncios de um grupo com título, texto, URL, status e
    review_status (um anúncio só veicula com review aprovado — normalmente
    leva poucos minutos)."""
    return _req("GET", "/ads", params={
        "ad_group_id": ad_group_id, "limit": limit,
        "after": after, "before": before, "order": order,
    })


@mcp.tool()
def ads_obter_anuncio(ad_id: str) -> str:
    """Detalhes de um anúncio (criativo completo + status de revisão)."""
    return _req("GET", f"/ads/{ad_id}")


@mcp.tool()
def ads_criar_anuncio(
    ad_group_id: str,
    name: str,
    payload_extra: dict,
    status: str = "paused",
) -> str:
    """Cria um anúncio num grupo. payload_extra recebe o corpo do criativo
    conforme a spec da conta — para chat cards tipicamente: {'spec':
    {'type': 'chat_card', 'title': '...', 'description': '...',
    'destination_url': 'https://...', 'image_file_id': 'file_...'}}.
    O título tem limite de 50 caracteres e a descrição 100 (mesmos limites da
    interface). image_file_id vem de ads_upload_imagem. Se retornar 400,
    o erro detalha os campos esperados — ajuste payload_extra e repita.
    Recomendo criar paused, conferir com ads_obter_anuncio e então ativar."""
    body: dict[str, Any] = {"ad_group_id": ad_group_id, "name": name, "status": status}
    body.update(payload_extra or {})
    return _req("POST", "/ads", body=body)


@mcp.tool()
def ads_atualizar_anuncio(ad_id: str, payload: dict) -> str:
    """Atualiza um anúncio. payload segue o mesmo formato do corpo de criação
    (campos parciais; ex.: {'status': 'paused'} ou {'spec': {...}})."""
    if not payload:
        return json.dumps({"erro": "payload vazio"}, ensure_ascii=False)
    return _req("POST", f"/ads/{ad_id}", body=payload)


@mcp.tool()
def ads_ativar_anuncio(ad_id: str) -> str:
    """Ativa um anúncio (veicula se grupo e campanha também estiverem ativos
    e o review estiver aprovado)."""
    return _req("POST", f"/ads/{ad_id}/activate")


@mcp.tool()
def ads_pausar_anuncio(ad_id: str) -> str:
    """Pausa um anúncio individual."""
    return _req("POST", f"/ads/{ad_id}/pause")


@mcp.tool()
def ads_arquivar_anuncio(ad_id: str) -> str:
    """Arquiva um anúncio (permanente)."""
    return _req("POST", f"/ads/{ad_id}/archive")


# ---------------------------------------------------------------- insights

def _insights_params(
    time_granularity: str,
    aggregation_level: Optional[str],
    data_inicio: Optional[str],
    data_fim: Optional[str],
    fields: Optional[list[str]],
    limit: int,
    segment: Optional[str],
) -> dict:
    params: dict[str, Any] = {
        "time_granularity": time_granularity,
        "limit": limit,
    }
    if aggregation_level:
        params["aggregation_level"] = aggregation_level
    if data_inicio and data_fim:
        params["time_ranges"] = [json.dumps({
            "date_range": {
                "since": data_inicio,
                "until": data_fim,
                "timezone": "America/Sao_Paulo",
            }
        })]
    if fields:
        params["fields"] = fields
    if segment:
        params["segments"] = [segment]
    return params


_CAMPOS_PADRAO = [
    "impressions", "clicks", "spend", "ctr", "cpc", "cpm",
    "campaign.name", "ad_group.name", "ad.name", "ad.title",
]


@mcp.tool()
def ads_insights_conta(
    time_granularity: str = "none",
    aggregation_level: str = "ad",
    data_inicio: Optional[str] = None,
    data_fim: Optional[str] = None,
    fields: Optional[list[str]] = None,
    limit: int = 100,
    segment: Optional[str] = None,
) -> str:
    """Performance da conta inteira. aggregation_level define o grão:
    'ad_account', 'campaign', 'ad_group' ou 'ad' (padrão 'ad' = uma linha por
    anúncio, ideal pra comparar temas). Datas 'YYYY-MM-DD' (fuso São Paulo,
    data_fim inclusiva). time_granularity: 'none' (total do período),
    'hourly', 'daily' ou 'monthly'. fields padrão: impressões, cliques,
    gasto, CTR, CPC, CPM + nomes. segment opcional: 'country' ou 'device'."""
    return _req("GET", "/ad_account/insights", params=_insights_params(
        time_granularity, aggregation_level, data_inicio, data_fim,
        fields or _CAMPOS_PADRAO, limit, segment,
    ))


@mcp.tool()
def ads_insights_campanha(
    campaign_id: str,
    time_granularity: str = "none",
    aggregation_level: str = "ad",
    data_inicio: Optional[str] = None,
    data_fim: Optional[str] = None,
    fields: Optional[list[str]] = None,
    limit: int = 100,
    segment: Optional[str] = None,
) -> str:
    """Performance de uma campanha. Mesmos parâmetros de ads_insights_conta;
    aggregation_level: 'campaign', 'ad_group' ou 'ad'."""
    return _req("GET", f"/campaigns/{campaign_id}/insights", params=_insights_params(
        time_granularity, aggregation_level, data_inicio, data_fim,
        fields or _CAMPOS_PADRAO, limit, segment,
    ))


@mcp.tool()
def ads_insights_grupo(
    ad_group_id: str,
    time_granularity: str = "none",
    aggregation_level: str = "ad",
    data_inicio: Optional[str] = None,
    data_fim: Optional[str] = None,
    fields: Optional[list[str]] = None,
    limit: int = 100,
    segment: Optional[str] = None,
) -> str:
    """Performance de um grupo de anúncios. aggregation_level: 'ad_group'
    ou 'ad'."""
    return _req("GET", f"/ad_groups/{ad_group_id}/insights", params=_insights_params(
        time_granularity, aggregation_level, data_inicio, data_fim,
        fields or _CAMPOS_PADRAO, limit, segment,
    ))


@mcp.tool()
def ads_insights_anuncio(
    ad_id: str,
    time_granularity: str = "daily",
    data_inicio: Optional[str] = None,
    data_fim: Optional[str] = None,
    fields: Optional[list[str]] = None,
    limit: int = 100,
) -> str:
    """Performance de um anúncio individual, por padrão em série diária."""
    return _req("GET", f"/ads/{ad_id}/insights", params=_insights_params(
        time_granularity, "ad", data_inicio, data_fim,
        fields or _CAMPOS_PADRAO, limit, None,
    ))


@mcp.tool()
def ads_insights_conversoes(
    aggregation_level: str,
    entity_ids: list[str],
    data_inicio: str,
    data_fim: str,
) -> str:
    """Totais de conversões atribuídas (requer pixel/CAPI configurado).
    aggregation_level: 'ad_account', 'campaign', 'ad_group' ou 'ad'.
    entity_ids: IDs das entidades. Datas 'YYYY-MM-DD'."""
    return _req("POST", "/conversions/insights", body={
        "aggregation_level": aggregation_level,
        "entity_ids": entity_ids,
        "time_ranges": [json.dumps({
            "date_range": {
                "since": data_inicio,
                "until": data_fim,
                "timezone": "America/Sao_Paulo",
            }
        })],
    })


# ---------------------------------------------------------------- arquivos e geo

@mcp.tool()
def ads_upload_imagem(image_url: str) -> str:
    """Faz upload de uma imagem por URL pública e retorna file_id para usar
    em anúncios ou favicon. PNG/JPG; para anúncios prefira quadrada
    >= 512x512px; favicon mínimo 128x128px."""
    return _req("POST", "/upload", body={"image_url": image_url})


@mcp.tool()
def ads_buscar_geo(q: str, limit: int = 20) -> str:
    """Busca IDs de localização (país, região, DMA) para segmentação
    geográfica de campanhas. Ex.: q='Rio de Janeiro'. Use os IDs retornados
    em location_ids ao criar/atualizar campanhas."""
    return _req("GET", "/geo_lookup/search", params={"q": q, "limit": limit})


# ---------------------------------------------------------------- públicos

@mcp.tool()
def ads_listar_publicos(
    limit: int = 50,
    after: Optional[str] = None,
    before: Optional[str] = None,
    order: str = "desc",
) -> str:
    """Lista públicos personalizados (custom audiences) da conta com contagens
    de identificadores enviados/correspondidos."""
    return _req("GET", "/custom_audiences", params={
        "limit": limit, "after": after, "before": before, "order": order,
    })


@mcp.tool()
def ads_obter_publico(custom_audience_id: str) -> str:
    """Detalhes de um público personalizado."""
    return _req("GET", f"/custom_audiences/{custom_audience_id}")


@mcp.tool()
def ads_criar_publico(
    name: str,
    members: list[dict],
    description: Optional[str] = None,
) -> str:
    """Cria público personalizado a partir de lista de contatos. members:
    [{'identifier_type': 'email'|'phone'|'email_sha256'|'phone_number_sha256',
    'value': '...'}]. ATENÇÃO LGPD: envie dados de pacientes apenas com base
    legal adequada; prefira os tipos _sha256 (hash antes do envio)."""
    body: dict[str, Any] = {"name": name, "members": members}
    if description:
        body["description"] = description
    return _req("POST", "/custom_audiences", body=body)


@mcp.tool()
def ads_arquivar_publico(custom_audience_id: str) -> str:
    """Arquiva um público personalizado."""
    return _req("POST", f"/custom_audiences/{custom_audience_id}/archive")


# ---------------------------------------------------------------- conversões

@mcp.tool()
def ads_criar_pixel(name: str, automatic_advanced_matching: bool = True) -> str:
    """Cria um pixel de conversão web (retorna pixel_id para instalar no
    site). Requer habilitação de conversões na conta (404 se não habilitado).
    automatic_advanced_matching liga o matching avançado automático."""
    return _req("POST", "/conversions/pixels", body={
        "name": name,
        "client_type": "web",
        "automatic_advanced_matching_enabled": automatic_advanced_matching,
    })


@mcp.tool()
def ads_criar_chave_conversao(name: str) -> str:
    """Cria uma chave da Conversions API (CAPI) para envio server-side de
    eventos. A chave retorna UMA vez — salve imediatamente em local seguro.
    Requer habilitação na conta."""
    return _req("POST", "/conversions/api_keys", body={"name": name})


@mcp.tool()
def ads_listar_eventos_conversao(
    limit: int = 50,
    after: Optional[str] = None,
    before: Optional[str] = None,
    order: str = "desc",
) -> str:
    """Lista configurações de eventos de conversão da conta (tipo de evento,
    janela de atribuição, fontes, campanhas vinculadas)."""
    return _req("GET", "/conversions/event_settings", params={
        "limit": limit, "after": after, "before": before, "order": order,
    })


@mcp.tool()
def ads_criar_evento_conversao(
    name: str,
    event_type: str,
    source_ids: list[str],
    attribution_window_days: int = 7,
    custom_event_name: Optional[str] = None,
) -> str:
    """Cria configuração de evento de conversão (ex.: lead, purchase) ligada
    a fontes (pixel_ids). event_type conforme eventos suportados da
    plataforma; para evento custom, informe custom_event_name."""
    body: dict[str, Any] = {
        "name": name,
        "event_type": event_type,
        "source_ids": source_ids,
        "attribution_window_days": attribution_window_days,
    }
    if custom_event_name:
        body["custom_event_name"] = custom_event_name
    return _req("POST", "/conversions/event_settings", body=body)


# ---------------------------------------------------------------- escape hatch

@mcp.tool()
def ads_requisicao_raw(
    method: str,
    path: str,
    query_params: Optional[dict] = None,
    body: Optional[dict] = None,
) -> str:
    """Chamada direta a qualquer endpoint da Ads API não coberto pelas outras
    ferramentas (ex.: Bulk API, Product Feeds, Delta Feeds). method:
    GET/POST. path relativo à base /v1 (ex.: '/bulk_jobs'). Use como último
    recurso ou para endpoints novos."""
    return _req(method.upper(), path, params=query_params, body=body)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
