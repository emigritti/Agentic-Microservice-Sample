"""
Customer Profile Agent
Orchestratore LangChain con tool calling, multi-step reasoning,
parallel execution e fallback handling.
"""

import asyncio
import time
import logging
import json
import re
from typing import Any, AsyncGenerator
import anthropic
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage, ToolMessage
from config import settings
from tools import ALL_TOOLS

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Sei un agente specializzato nel costruire profili completi dei clienti.

## Strategia di esecuzione (SEGUI SEMPRE QUESTO ORDINE):

1. **STEP 1 - Anagrafica**: Chiama `get_customer_info` per verificare che il cliente esista
   - Se il cliente non esiste, restituisci un errore chiaro e FERMATI
   
2. **STEP 2 - Dati paralleli**: Chiama `fetch_customer_data_parallel` per ottenere
   ordini, loyalty e supporto in una sola chiamata efficiente
   
3. **STEP 3 - Raccomandazioni**: Chiama `get_product_recommendations` per i prodotti suggeriti

4. **STEP 4 - Sintesi**: Costruisci e restituisci il profilo completo in JSON strutturato

## Gestione errori:
- Se `fetch_customer_data_parallel` fallisce per un sotto-servizio, usa i tool singoli
  (`get_order_history`, `get_loyalty_status`, `get_support_history`) come fallback
- Documenta sempre nella risposta quali dati non sono stati recuperati e perché

## Output finale:
Restituisci SEMPRE un JSON valido con questa struttura:
{
  "customer_id": "...",
  "profile": {
    "personal": { nome, email, phone, segment, since },
    "orders": { total, last_order_date, total_spent, avg_order_value, recent_orders },
    "loyalty": { tier, points, redeem_available, next_tier, points_needed },
    "support": { total_tickets, open_tickets, avg_rating, satisfaction_level },
    "recommendations": [ { name, price, score } ]
  },
  "insights": {
    "ltv_estimate": "...",
    "churn_risk": "low|medium|high",
    "engagement_score": 0-100,
    "summary": "breve sintesi in italiano"
  },
  "execution": {
    "steps_taken": [...],
    "tools_called": [...],
    "parallel_execution": true/false,
    "fallbacks_used": [...]
  }
}
"""


class CustomerProfileAgent:
    def __init__(self):
        self.llm = ChatAnthropic(
            model=settings.AGENT_MODEL,
            anthropic_api_key=settings.ANTHROPIC_API_KEY,
            temperature=0,
        )
        self.llm_with_tools = self.llm.bind_tools(ALL_TOOLS)
        self.tools_map = {t.name: t for t in ALL_TOOLS}

    async def _invoke_with_retry(self, messages, max_retries: int = 5, base_delay: float = 2.0):
        """Invoke LLM with exponential backoff on 529 overload errors."""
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
        """Esegue un singolo tool call e restituisce il risultato come stringa."""
        tool_name = tool_call["name"]
        tool_args = tool_call["args"]
        tool_id = tool_call["id"]

        logger.info(f"Executing tool: {tool_name} args={tool_args}")

        if tool_name not in self.tools_map:
            return f"Tool '{tool_name}' non trovato"

        tool_fn = self.tools_map[tool_name]
        try:
            result = await tool_fn.ainvoke(tool_args)
            return str(result)
        except Exception as e:
            logger.error(f"Tool {tool_name} failed: {e}")
            return f"Errore nell'esecuzione di {tool_name}: {str(e)}"

    async def run(self, customer_id: str) -> dict:
        """
        Esegue l'agente in modalità agentica con agentic loop completo.
        Ritorna il profilo completo + trace di esecuzione.
        """
        start_time = time.time()
        steps = []
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=f"Costruisci il profilo completo del cliente con ID: {customer_id}")
        ]

        iteration = 0
        max_iterations = 10

        logger.info(f"Starting agent for customer_id={customer_id}")

        while iteration < max_iterations:
            iteration += 1
            logger.info(f"Agent iteration {iteration}")

            # LLM call
            response = await self._invoke_with_retry(messages)
            messages.append(response)

            # Se non ci sono tool calls → risposta finale
            if not response.tool_calls:
                logger.info("Agent finished - no more tool calls")
                break

            # Esecuzione parallela di tutti i tool calls in questo step
            step_tools = [tc["name"] for tc in response.tool_calls]
            steps.append({
                "iteration": iteration,
                "tools_called": step_tools,
                "parallel": len(response.tool_calls) > 1
            })
            logger.info(f"Executing {len(response.tool_calls)} tools in parallel: {step_tools}")

            # Parallel execution se più tool nello stesso step
            tool_results = await asyncio.gather(*[
                self._execute_tool(tc) for tc in response.tool_calls
            ])

            # Aggiungi ToolMessage per ogni risultato
            for tc, result in zip(response.tool_calls, tool_results):
                messages.append(ToolMessage(
                    content=result,
                    tool_call_id=tc["id"]
                ))

        elapsed = round(time.time() - start_time, 3)
        final_text = response.content if isinstance(response.content, str) else str(response.content)

        # Prova a parsare il JSON dalla risposta
        import json
        import re
        profile_data = None
        json_match = re.search(r'\{.*\}', final_text, re.DOTALL)
        if json_match:
            try:
                profile_data = json.loads(json_match.group())
            except json.JSONDecodeError:
                pass

        return {
            "customer_id": customer_id,
            "success": profile_data is not None,
            "profile": profile_data,
            "raw_response": final_text if profile_data is None else None,
            "execution_meta": {
                "iterations": iteration,
                "steps": steps,
                "elapsed_ms": int(elapsed * 1000),
                "model": settings.AGENT_MODEL,
            }
        }

    async def run_stream(self, customer_id: str) -> AsyncGenerator[dict, None]:
        """
        Async generator: emette eventi SSE durante l'esecuzione dell'agente.
        Tipi di evento: start, thinking, tool_start, tool_done, complete, error
        """
        start_time = time.time()
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=f"Costruisci il profilo completo del cliente con ID: {customer_id}")
        ]

        yield {"type": "start", "customer_id": customer_id}

        iteration = 0
        response = None

        while iteration < 10:
            iteration += 1
            yield {"type": "thinking", "iteration": iteration}

            response = await self._invoke_with_retry(messages)
            messages.append(response)

            if not response.tool_calls:
                logger.info("Agent finished - no more tool calls")
                break

            parallel = len(response.tool_calls) > 1
            logger.info(f"Iteration {iteration}: executing {len(response.tool_calls)} tools (parallel={parallel})")

            for tc in response.tool_calls:
                yield {
                    "type": "tool_start",
                    "tool": tc["name"],
                    "args": tc["args"],
                    "parallel": parallel,
                    "iteration": iteration,
                }

            tool_results = await asyncio.gather(*[
                self._execute_tool(tc) for tc in response.tool_calls
            ])

            for tc, result in zip(response.tool_calls, tool_results):
                messages.append(ToolMessage(content=result, tool_call_id=tc["id"]))
                yield {
                    "type": "tool_done",
                    "tool": tc["name"],
                    "result": result[:800],
                    "iteration": iteration,
                }

        elapsed_ms = int((time.time() - start_time) * 1000)

        profile_data = None
        if response:
            final_text = response.content if isinstance(response.content, str) else str(response.content)
            match = re.search(r'\{.*\}', final_text, re.DOTALL)
            if match:
                try:
                    profile_data = json.loads(match.group())
                except Exception:
                    pass

        yield {
            "type": "complete",
            "profile": profile_data,
            "elapsed_ms": elapsed_ms,
            "success": profile_data is not None,
        }
