"""
Refund Agent - Autonomous Planning & Task Decomposition.

Dimostra come un agente LLM:
  1. Riceve un obiettivo ad alto livello ("Rimborsa ordine X")
  2. Scompone autonomamente in sotto-task (Task Decomposition)
  3. Decide se proseguire o fermarsi in base ai risultati di ogni step
  4. Adatta il piano a scenari happy e unhappy
"""

import asyncio
import time
import logging
import json
import re
from typing import AsyncGenerator

import anthropic
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from config import settings
from tools import ALL_TOOLS

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Sei un agente autonomo specializzato nell'elaborazione di rimborsi ordini e-commerce.

## OBIETTIVO
Ricevi una richiesta di rimborso per un ordine specifico e devi pianificare ed eseguire
AUTONOMAMENTE i sotto-task necessari, adattando il piano in base ai risultati di ogni step.

## TASK DECOMPOSITION — Il tuo piano di lavoro
Quando ricevi "Rimborsa l'ordine [ID]", scomponi l'obiettivo in questi sotto-task:

**SOTTO-TASK 1 — Verifica Eleggibilità** → `check_order_status`
- Verifica che l'ordine esista nel sistema
- Verifica che lo stato sia "delivered" (consegnato al cliente)
- DECISIONE: se non trovato o non idoneo → STOP, non procedere

**SOTTO-TASK 2 — Calcolo Rimborso** → `calculate_refund_amount`
- Si esegue SOLO se il sotto-task 1 ha avuto esito positivo
- Calcola la penale in base ai giorni trascorsi dalla consegna
- DECISIONE: determina l'importo esatto del rimborso

**SOTTO-TASK 3 — Elaborazione Pagamento** → `process_refund_payment`
- Si esegue SOLO dopo aver calcolato l'importo
- Invia la richiesta al gateway di pagamento
- DECISIONE: se il gateway fallisce, comunica l'errore con dettagli tecnici

## AUTONOMIA E DECISION MAKING
- Non procedere mai al passo successivo se il precedente ha fallito
- Il tuo valore è nel RAGIONARE sul contesto e ADATTARE il piano, non eseguire step fissi
- Documenta nel JSON finale le decisioni prese e il perché

## OUTPUT FINALE
Restituisci SEMPRE e SOLO un JSON valido (senza markdown, senza testo aggiuntivo):
{
  "order_id": "...",
  "success": true/false,
  "result": {
    "customer": "nome completo",
    "product": "nome prodotto",
    "original_amount": 0.00,
    "penalty_pct": 0,
    "penalty_amount": 0.00,
    "refund_amount": 0.00,
    "transaction_id": null,
    "estimated_days": null,
    "policy_applied": "descrizione policy"
  },
  "execution": {
    "tasks_completed": ["Verifica Eleggibilità", "Calcolo Rimborso", "Elaborazione Pagamento"],
    "tasks_skipped": [],
    "stopped_early": false,
    "stop_reason": null
  },
  "message": "Messaggio chiaro e leggibile in italiano che spiega l'esito al cliente"
}"""


class RefundAgent:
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
                    logger.warning(f"API overloaded (529), retry {attempt+1}/{max_retries} in {delay:.1f}s")
                    await asyncio.sleep(delay)
                else:
                    raise

    async def _execute_tool(self, tool_call: dict) -> str:
        tool_name = tool_call["name"]
        tool_args = tool_call["args"]
        logger.info(f"Executing tool: {tool_name} args={tool_args}")
        if tool_name not in self.tools_map:
            return f"Tool '{tool_name}' non trovato"
        try:
            result = await self.tools_map[tool_name].ainvoke(tool_args)
            return str(result)
        except Exception as e:
            logger.error(f"Tool {tool_name} failed: {e}")
            return f"Errore nell'esecuzione di {tool_name}: {str(e)}"

    def _extract_text(self, response) -> str:
        """Estrae il testo (ragionamento) dalla risposta LLM, escludendo i tool_use blocks."""
        content = response.content
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            texts = [
                b["text"]
                for b in content
                if isinstance(b, dict) and b.get("type") == "text" and b.get("text", "").strip()
            ]
            return " ".join(texts).strip()
        return ""

    def _parse_result(self, text: str) -> dict | None:
        """Prova a parsare il JSON dal testo della risposta finale."""
        for pattern in [
            r'```json\s*(.*?)\s*```',
            r'```\s*(\{.*?\})\s*```',
            r'(\{.*\})',
        ]:
            match = re.search(pattern, text, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(1))
                except json.JSONDecodeError:
                    continue
        return None

    async def run(self, order_id: str) -> dict:
        """Esegue l'agente in modalità sincrona. Ritorna il risultato completo."""
        start_time = time.time()
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=f"Rimborsa l'ordine: {order_id}"),
        ]
        iteration = 0
        response = None

        while iteration < 10:
            iteration += 1
            response = await self._invoke_with_retry(messages)
            messages.append(response)

            if not response.tool_calls:
                break

            tool_results = await asyncio.gather(*[
                self._execute_tool(tc) for tc in response.tool_calls
            ])
            for tc, result in zip(response.tool_calls, tool_results):
                messages.append(ToolMessage(content=result, tool_call_id=tc["id"]))

        elapsed = round(time.time() - start_time, 3)
        final_text = self._extract_text(response) if response else ""
        result_data = self._parse_result(final_text)

        return {
            "order_id": order_id,
            "success": result_data is not None and result_data.get("success", False),
            "result": result_data,
            "raw_response": final_text if result_data is None else None,
            "execution_meta": {
                "iterations": iteration,
                "elapsed_ms": int(elapsed * 1000),
                "model": settings.AGENT_MODEL,
            },
        }

    async def run_stream(self, order_id: str) -> AsyncGenerator[dict, None]:
        """
        Async generator per SSE streaming.
        Emette: start, thinking, reasoning, tool_start, tool_done, complete, error
        """
        start_time = time.time()
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=f"Rimborsa l'ordine: {order_id}"),
        ]

        yield {"type": "start", "order_id": order_id}

        iteration = 0
        response = None

        while iteration < 10:
            iteration += 1
            yield {"type": "thinking", "iteration": iteration}

            response = await self._invoke_with_retry(messages)
            messages.append(response)

            # Emetti il testo di ragionamento/pianificazione dell'agente
            reasoning = self._extract_text(response)
            if reasoning and response.tool_calls:
                yield {"type": "reasoning", "text": reasoning, "iteration": iteration}

            if not response.tool_calls:
                # Se c'è testo ma nessun tool call, è la risposta finale
                if reasoning:
                    yield {"type": "reasoning", "text": reasoning, "iteration": iteration}
                break

            # Emetti tool_start per ogni tool che l'agente ha deciso di chiamare
            for tc in response.tool_calls:
                yield {
                    "type": "tool_start",
                    "tool": tc["name"],
                    "args": tc["args"],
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
                    "result": result[:600],
                    "iteration": iteration,
                }

        elapsed_ms = int((time.time() - start_time) * 1000)
        final_text = self._extract_text(response) if response else ""
        result_data = self._parse_result(final_text)

        yield {
            "type": "complete",
            "result": result_data,
            "elapsed_ms": elapsed_ms,
            "success": result_data is not None and result_data.get("success", False),
        }
