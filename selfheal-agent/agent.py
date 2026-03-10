"""
Self-Healing Agent — Ragionamento e Auto-correzione.

Dimostra come un agente LLM:
  1. Rileva errori nelle risposte API (503, 404, dati corrotti)
  2. Ragiona sulla causa e sceglie una strategia correttiva
  3. Esegue la correzione: retry, endpoint alternativo, magazzino diverso, ricerca
  4. Documenta tutte le correzioni applicate nel report finale

Il metodo run_stream() traccia le chiamate fallite e classifica ogni
tool call successiva come: retry | fallback | warehouse_fallback | search_fallback.
Questi metadati vengono inclusi negli eventi SSE per la visualizzazione nel frontend.
"""

import asyncio
import json
import re
import time
import logging
from typing import AsyncGenerator

import anthropic
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from config import settings
from tools import ALL_TOOLS

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Sei un agente specializzato nella verifica di prodotti e gestione inventario.
Hai accesso a API esterne che possono essere temporaneamente inaffidabili.

## PRINCIPIO FONDAMENTALE
Non arrenderti mai al primo errore. Analizza l'errore ricevuto, spiega nel tuo ragionamento
cosa sta succedendo e cosa farai, poi applica la strategia correttiva appropriata.

## STRATEGIE DI AUTO-CORREZIONE

### Errore 503 / ServiceUnavailable (servizio temporaneamente non disponibile)
→ SPIEGA: "Ho ricevuto un errore 503 da [tool]. Questo indica un problema transitorio."
→ AZIONE: Richiama lo stesso tool (1 retry massimo)
→ SE FALLISCE ANCORA: prova tool alternativi o get_service_status()

### Errore 404 con EndpointDeprecated / use_legacy_api: true
→ SPIEGA: "Il prodotto è stato migrato. L'endpoint v2 restituisce 404."
→ AZIONE: Usa lookup_product_legacy come alternativa

### Magazzino specifico non disponibile (WarehouseUnavailable)
→ SPIEGA: "Il magazzino [X] è irraggiungibile. Provo l'alternativo."
→ AZIONE: check_warehouse_stock con l'altro magazzino (A→B oppure B→A)

### Dati anomali ricevuti (stock < 0, prezzo -1, supplier_id null, active null)
→ SPIEGA: "I dati ricevuti contengono anomalie: [lista anomalie]."
→ AZIONE: Usa search_products per trovare dati affidabili
→ CONFRONTA le due versioni e usa quella attendibile

### Failure multipli / totale
→ SPIEGA: "Ho incontrato errori su più sistemi. Verifico lo stato generale."
→ AZIONE: Chiama get_service_status() per la diagnostica
→ REPORT: Elenca cosa è operativo, cosa è down, suggerisci azioni

## FORMATO RISPOSTA FINALE
Struttura SEMPRE il report così:

**✓ Dati confermati** — cosa hai trovato con successo e da quale fonte
**⚡ Auto-correzioni applicate** — errori incontrati e strategie usate (formato: "Errore → Correzione → Esito")
**⚠ Dati non disponibili** — cosa manca e perché (se applicabile)
**📋 Raccomandazioni** — azioni operative per l'operatore umano"""


# ─── Classificazione correzioni ───────────────────────────────────────────────

def _make_call_key(tool_name: str, args: dict) -> str:
    """Chiave univoca per tracciare una chiamata (tool + argomenti principali)."""
    if tool_name == "check_warehouse_stock":
        return f"{tool_name}:{args.get('product_id', '')}:{args.get('warehouse', 'A').upper()}"
    return f"{tool_name}:{args.get('product_id', args.get('query', args.get('supplier_id', '')))}"


def _classify_correction(tool_name: str, args: dict, failed_keys: set[str]) -> str | None:
    """
    Classifica se una tool call è una correzione rispetto alle chiamate precedenti fallite.

    Tipi restituiti:
      retry             — stesso tool, stessi args, riprovato dopo errore
      fallback          — lookup_product_legacy dopo lookup_product fallito
      warehouse_fallback — check_warehouse_stock con magazzino diverso
      search_fallback   — search_products dopo fallimento catalog
    """
    key = _make_call_key(tool_name, args)

    # Retry: stessa chiave già fallita
    if key in failed_keys:
        return "retry"

    # Fallback legacy
    if tool_name == "lookup_product_legacy":
        base_key = _make_call_key("lookup_product", args)
        if base_key in failed_keys:
            return "fallback"

    # Warehouse alternativo
    if tool_name == "check_warehouse_stock":
        pid = args.get("product_id", "")
        wh = args.get("warehouse", "A").upper()
        alt_wh = "B" if wh == "A" else "A"
        alt_key = f"check_warehouse_stock:{pid}:{alt_wh}"
        if alt_key in failed_keys:
            return "warehouse_fallback"

    # Search fallback dopo catalog failure
    if tool_name == "search_products":
        if any(k.startswith("lookup_product:") for k in failed_keys):
            return "search_fallback"

    return None


def _is_error_result(result: str) -> bool:
    """Determina se il risultato di un tool è un errore."""
    try:
        raw = result.replace("'", '"').replace("True", "true").replace("False", "false").replace("None", "null")
        d = json.loads(raw)
        return bool(d.get("error") or d.get("ErrorCode"))
    except Exception:
        return any(kw in result.lower() for kw in ("error", "unavailable", "503", "not found"))


def _has_data_anomaly(result: str) -> bool:
    """Rileva dati corrotti: stock negativo, prezzo -1, active null."""
    try:
        raw = result.replace("'", '"').replace("True", "true").replace("False", "false").replace("None", "null")
        d = json.loads(raw)
        return (
            isinstance(d.get("price"), (int, float)) and d["price"] < 0
            or isinstance(d.get("lead_time_days"), (int, float)) and d["lead_time_days"] < 0
            or d.get("supplier_id") is None
            or d.get("active") is None
        )
    except Exception:
        return False


# ─── Agente ───────────────────────────────────────────────────────────────────

class SelfHealAgent:
    def __init__(self):
        self.llm = ChatAnthropic(
            model=settings.AGENT_MODEL,
            anthropic_api_key=settings.ANTHROPIC_API_KEY,
            temperature=0,
        )
        self.llm_with_tools = self.llm.bind_tools(ALL_TOOLS)
        self.tools_map = {t.name: t for t in ALL_TOOLS}

    async def _invoke_with_retry(self, messages, max_retries: int = 5, base_delay: float = 2.0):
        for attempt in range(max_retries):
            try:
                return await self.llm_with_tools.ainvoke(messages)
            except anthropic.InternalServerError as e:
                if e.status_code == 529 and attempt < max_retries - 1:
                    delay = base_delay * (2 ** attempt)
                    logger.warning(f"API overloaded (529), retry {attempt + 1}/{max_retries} in {delay:.1f}s")
                    await asyncio.sleep(delay)
                else:
                    raise

    async def _execute_tool(self, tool_call: dict) -> str:
        tool_name = tool_call["name"]
        tool_args = tool_call["args"]
        logger.info(f"Executing tool: {tool_name} args={tool_args}")
        if tool_name not in self.tools_map:
            return json.dumps({"error": f"Tool '{tool_name}' non trovato"})
        try:
            result = await self.tools_map[tool_name].ainvoke(tool_args)
            return str(result)
        except Exception as e:
            logger.error(f"Tool {tool_name} failed: {e}")
            return json.dumps({"error": str(e)})

    def _extract_text(self, response) -> str:
        content = response.content
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            return " ".join(
                b["text"] for b in content
                if isinstance(b, dict) and b.get("type") == "text" and b.get("text", "").strip()
            ).strip()
        return ""

    def _parse_json(self, text: str) -> dict | None:
        for pattern in [r'```json\s*(.*?)\s*```', r'```\s*(\{.*?\})\s*```', r'(\{.*\})']:
            m = re.search(pattern, text, re.DOTALL)
            if m:
                try:
                    return json.loads(m.group(1))
                except json.JSONDecodeError:
                    continue
        return None

    async def run_stream(self, query: str) -> AsyncGenerator[dict, None]:
        """
        Async generator per SSE.

        Ogni tool_start include i campi:
          correction_type: "retry" | "fallback" | "warehouse_fallback" | "search_fallback" | null
          attempt_number:  int (1 per prima chiamata, 2+ per retry)

        Ogni tool_done include:
          is_error: bool
          has_anomaly: bool (dati corrotti ma non errore HTTP)
        """
        start_time = time.time()
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=query),
        ]

        yield {"type": "start", "query": query}

        # Tracciamento per correzione detection
        failed_keys: set[str] = set()
        attempt_counters: dict[str, int] = {}  # key → numero di tentativi totali
        corrections_log: list[dict] = []

        iteration = 0
        response = None

        while iteration < 10:
            iteration += 1
            yield {"type": "thinking", "iteration": iteration}

            response = await self._invoke_with_retry(messages)
            messages.append(response)

            # Emetti testo di ragionamento se presente
            reasoning = self._extract_text(response)
            if reasoning and response.tool_calls:
                yield {"type": "reasoning", "text": reasoning, "iteration": iteration}

            if not response.tool_calls:
                if reasoning:
                    yield {"type": "reasoning", "text": reasoning, "iteration": iteration}
                break

            # Emetti tool_start con metadati di correzione
            for tc in response.tool_calls:
                name = tc["name"]
                args = tc["args"]
                key = _make_call_key(name, args)
                correction_type = _classify_correction(name, args, failed_keys)

                attempt_counters[key] = attempt_counters.get(key, 0) + 1
                attempt_number = attempt_counters[key]

                yield {
                    "type": "tool_start",
                    "tool": name,
                    "args": args,
                    "correction_type": correction_type,
                    "attempt_number": attempt_number,
                    "iteration": iteration,
                }

            # Esecuzione parallela
            tool_results = await asyncio.gather(*[
                self._execute_tool(tc) for tc in response.tool_calls
            ])

            for tc, result in zip(response.tool_calls, tool_results):
                messages.append(ToolMessage(content=result, tool_call_id=tc["id"]))
                name = tc["name"]
                args = tc["args"]
                key = _make_call_key(name, args)

                is_err = _is_error_result(result)
                has_anomaly = not is_err and _has_data_anomaly(result)

                if is_err:
                    failed_keys.add(key)
                    correction_type = _classify_correction(name, args, failed_keys - {key})
                    corrections_log.append({
                        "tool": name,
                        "key": key,
                        "error_type": "api_error",
                        "correction_type": None,  # la correzione arriva nel prossimo step
                    })
                elif has_anomaly:
                    corrections_log.append({
                        "tool": name,
                        "key": key,
                        "error_type": "data_anomaly",
                        "correction_type": None,
                    })

                yield {
                    "type": "tool_done",
                    "tool": name,
                    "args": args,
                    "result": result[:600],
                    "is_error": is_err,
                    "has_anomaly": has_anomaly,
                    "iteration": iteration,
                }

        elapsed_ms = int((time.time() - start_time) * 1000)
        final_text = self._extract_text(response) if response else ""

        yield {
            "type": "complete",
            "answer": final_text,
            "elapsed_ms": elapsed_ms,
            "success": bool(final_text),
            "corrections_count": len([k for k in failed_keys]),
            "total_tool_calls": sum(attempt_counters.values()),
        }
