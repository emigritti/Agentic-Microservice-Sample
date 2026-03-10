"""
Enterprise Integration Agent.

Dimostra la selezione autonoma del tool giusto al momento giusto:
l'agente riceve una query in linguaggio naturale e decide autonomamente
quali sistemi aziendali interrogare (Inventory, HR, CRM, Finance).
"""

import asyncio
import time
import logging
from typing import AsyncGenerator

import anthropic
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from config import settings
from tools import ALL_TOOLS, TOOL_SYSTEM_MAP

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Sei un assistente operativo aziendale con accesso diretto a 4 sistemi aziendali via API REST.

## Sistemi e tool disponibili:
- **Magazzino** [Inventory]: check_stock, create_reorder
- **Risorse Umane** [HR]: get_employee_info, get_team_status
- **CRM** [Vendite]: get_account_info, get_account_deals
- **Contabilità** [Finance]: get_invoice, send_payment_reminder

## Regole per la selezione dei tool:
1. Analizza la richiesta e identifica QUALI sistemi sono rilevanti — non chiamare mai tool non necessari
2. Se più tool sono indipendenti tra loro, richiedili nella stessa risposta (esecuzione parallela)
3. Se hai bisogno di un dato da un tool per decidere quale altro tool chiamare, usa step sequenziali
4. Azioni WRITE (create_reorder, send_payment_reminder): eseguile solo se la richiesta lo prevede esplicitamente

## Formato risposta:
Rispondi in italiano con un report operativo strutturato. Cita sempre la fonte del dato (es. [CRM], [Magazzino]).
Includi: dati recuperati, analisi della situazione, eventuali azioni eseguite, raccomandazioni operative."""


class EnterpriseAgent:
    def __init__(self):
        self.llm = ChatAnthropic(
            model=settings.AGENT_MODEL,
            anthropic_api_key=settings.ANTHROPIC_API_KEY,
            temperature=0,
        )
        self.llm_with_tools = self.llm.bind_tools(ALL_TOOLS)
        self.tools_map = {t.name: t for t in ALL_TOOLS}

    async def _invoke_with_retry(self, messages, max_retries: int = 5, base_delay: float = 2.0):
        """Invoke LLM con exponential backoff su errori 529 (API overload)."""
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
        """Estrae il testo di ragionamento dalla risposta LLM."""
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

    async def run_stream(self, query: str) -> AsyncGenerator[dict, None]:
        """
        Async generator per SSE streaming.
        Emette: start, thinking, reasoning, tool_start, tool_done, complete, error.

        Ogni evento tool_start/tool_done include il campo 'system' che indica
        quale sistema aziendale è stato coinvolto.
        """
        start_time = time.time()
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=query),
        ]

        yield {"type": "start", "query": query}

        iteration = 0
        response = None

        while iteration < 10:
            iteration += 1
            yield {"type": "thinking", "iteration": iteration}

            response = await self._invoke_with_retry(messages)
            messages.append(response)

            # Emetti il testo di ragionamento/pianificazione, se presente
            reasoning = self._extract_text(response)
            if reasoning and response.tool_calls:
                yield {"type": "reasoning", "text": reasoning, "iteration": iteration}

            if not response.tool_calls:
                if reasoning:
                    yield {"type": "reasoning", "text": reasoning, "iteration": iteration}
                break

            # Emetti tool_start per ogni tool con il campo system
            parallel = len(response.tool_calls) > 1
            for tc in response.tool_calls:
                system = TOOL_SYSTEM_MAP.get(tc["name"], "unknown")
                yield {
                    "type": "tool_start",
                    "tool": tc["name"],
                    "system": system,
                    "args": tc["args"],
                    "parallel": parallel,
                    "iteration": iteration,
                }

            # Esecuzione parallela di tutti i tool nello stesso step
            tool_results = await asyncio.gather(*[
                self._execute_tool(tc) for tc in response.tool_calls
            ])

            for tc, result in zip(response.tool_calls, tool_results):
                messages.append(ToolMessage(content=result, tool_call_id=tc["id"]))
                system = TOOL_SYSTEM_MAP.get(tc["name"], "unknown")
                yield {
                    "type": "tool_done",
                    "tool": tc["name"],
                    "system": system,
                    "result": result[:800],
                    "iteration": iteration,
                }

        elapsed_ms = int((time.time() - start_time) * 1000)
        final_text = self._extract_text(response) if response else ""

        yield {
            "type": "complete",
            "answer": final_text,
            "elapsed_ms": elapsed_ms,
            "success": bool(final_text),
        }
