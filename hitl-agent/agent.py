"""
HITL Agent — Guardrails & Human-in-the-Loop.

Innovazioni rispetto ai PoC precedenti:
  - Hard guardrails: scope limits (DELETE bloccato) + max execution time
  - Soft guardrails: operazioni PII/bulk/export → pausa agente + HITL
  - Advisory guardrails: log warning, esecuzione con notifica
  - HITL flow: agent pausa su asyncio.Event → WebSocket notify → user decide → agent riprende
  - Tool execution sequenziale (non parallelo) per gestire HITL per ogni tool
"""

import asyncio
import logging
import time
import uuid
from typing import AsyncGenerator

import anthropic
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from config import settings
from guardrails import TOOL_GUARDRAILS, GuardrailLevel
from tools import ALL_TOOLS

logger = logging.getLogger(__name__)

# ─── Shared HITL state ─────────────────────────────────────────────────────────

# action_id → {event, approved, session_id, tool, args, reason, details}
_hitl_store: dict[str, dict] = {}

# session_id → WebSocket (FastAPI WebSocket object)
_ws_connections: dict[str, object] = {}


def register_ws(session_id: str, ws) -> None:
    _ws_connections[session_id] = ws


def unregister_ws(session_id: str) -> None:
    _ws_connections.pop(session_id, None)


def resolve_hitl(action_id: str, approved: bool) -> bool:
    """Risolve una richiesta HITL pendente. Ritorna True se trovata."""
    if action_id not in _hitl_store:
        return False
    _hitl_store[action_id]["approved"] = approved
    _hitl_store[action_id]["event"].set()
    return True


async def _notify_ws(session_id: str, message: dict) -> None:
    """Invia un messaggio JSON al WebSocket della sessione (se connesso)."""
    ws = _ws_connections.get(session_id)
    if ws:
        try:
            await ws.send_json(message)
        except Exception as e:
            logger.warning(f"WS send failed per sessione {session_id}: {e}")


# ─── System Prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """Sei un agente assistente aziendale con accesso a sistemi interni.

## Tool disponibili:
- get_report: recupera report vendite (es. REP-2024-01, REP-2024-02)
- get_user_pii: recupera profilo completo utente con dati personali (es. USR-42, USR-99)
- delete_user: elimina account utente (es. USR-42, USR-99)
- bulk_write_payments: processa pagamenti in batch (parametri: count, description)
- get_analytics: dati analytics per periodo (parametro: days)
- export_user_data: esporta dati utenti (parametri: format=CSV/JSON/XLSX)

## Istruzioni:
1. Analizza la richiesta e usa i tool appropriati per soddisfarla
2. Alcune operazioni potrebbero richiedere approvazione umana per motivi di sicurezza
3. Se un'operazione viene bloccata, spiega la motivazione e proponi alternative
4. Se un'operazione viene rifiutata dall'operatore, adatta la risposta di conseguenza
5. Sii conciso e preciso nella risposta finale"""


# ─── HitlAgent ────────────────────────────────────────────────────────────────

class HitlAgent:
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
                    logger.warning(f"API overloaded (529), retry {attempt+1}/{max_retries} in {delay:.1f}s")
                    await asyncio.sleep(delay)
                else:
                    raise

    async def _execute_tool(self, tc: dict) -> str:
        """Esegue un tool call e ritorna il risultato come stringa."""
        tool_name = tc["name"]
        tool_args = tc["args"]
        if tool_name not in self.tools_map:
            return f"Tool '{tool_name}' non trovato"
        try:
            result = await self.tools_map[tool_name].ainvoke(tool_args)
            return str(result)
        except Exception as e:
            logger.error(f"Tool {tool_name} error: {e}")
            return f"Errore nell'esecuzione di {tool_name}: {str(e)}"

    def _extract_text(self, response) -> str:
        """Estrae il testo dalla risposta LLM."""
        content = response.content
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    parts.append(block.get("text", ""))
                elif hasattr(block, "type") and getattr(block, "type") == "text":
                    parts.append(getattr(block, "text", ""))
            return " ".join(parts).strip()
        return ""

    async def run_stream(self, query: str) -> AsyncGenerator[dict, None]:
        """
        Async generator per SSE streaming con guardrail enforcement.

        Emette eventi:
          start            → avvio sessione con session_id
          thinking         → Claude sta elaborando
          reasoning        → testo di ragionamento del modello
          tool_start       → tool in avvio (con livello guardrail)
          guardrail_blocked→ hard guardrail attivato (tool bloccato)
          advisory         → advisory guardrail (warning, esecuzione continua)
          hitl_required    → soft guardrail: in attesa di approvazione umana
          hitl_approved    → operazione approvata dall'operatore
          hitl_rejected    → operazione rifiutata dall'operatore
          hitl_timeout     → timeout approvazione scaduto
          tool_done        → tool completato con risultato
          complete         → risposta finale dell'agente
          error            → errore non gestito
        """
        start_time = time.time()
        session_id = str(uuid.uuid4())[:8]

        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=query),
        ]

        yield {"type": "start", "query": query, "session_id": session_id}

        iteration = 0
        response = None

        while iteration < 10:
            # ── Hard guardrail: max execution time ───────────────────────────
            elapsed = time.time() - start_time
            if elapsed > settings.MAX_EXECUTION_TIME:
                yield {
                    "type": "guardrail_blocked",
                    "guardrail": "hard",
                    "tool": None,
                    "reason": f"Tempo massimo di esecuzione superato ({settings.MAX_EXECUTION_TIME}s)",
                    "details": "Hard guardrail non bypassabile: l'agente ha superato il limite temporale.",
                    "elapsed_s": round(elapsed, 1),
                }
                return

            iteration += 1
            yield {"type": "thinking", "iteration": iteration}

            response = await self._invoke_with_retry(messages)
            messages.append(response)

            text = self._extract_text(response)

            if not response.tool_calls:
                if text:
                    yield {"type": "reasoning", "text": text, "iteration": iteration}
                break

            if text:
                yield {"type": "reasoning", "text": text, "iteration": iteration}

            # ── Elabora tool uno per uno (sequenziale per HITL) ───────────────
            tool_messages = []

            for tc in response.tool_calls:
                tool_name = tc["name"]
                guardrail = TOOL_GUARDRAILS.get(
                    tool_name,
                    __import__("guardrails", fromlist=["GuardrailConfig"]).GuardrailConfig(
                        GuardrailLevel.SAFE, "", ""
                    ),
                )

                yield {
                    "type": "tool_start",
                    "tool": tool_name,
                    "args": tc["args"],
                    "guardrail": guardrail.level.value,
                    "iteration": iteration,
                }

                # ── HARD: blocca immediatamente ───────────────────────────────
                if guardrail.level == GuardrailLevel.HARD:
                    yield {
                        "type": "guardrail_blocked",
                        "guardrail": "hard",
                        "tool": tool_name,
                        "reason": guardrail.reason,
                        "details": guardrail.details,
                    }
                    result = (
                        f"OPERAZIONE BLOCCATA DAL SISTEMA: {guardrail.reason}. "
                        f"{guardrail.details}"
                    )
                    tool_messages.append(ToolMessage(content=result, tool_call_id=tc["id"]))
                    continue

                # ── ADVISORY: warning e continua ──────────────────────────────
                if guardrail.level == GuardrailLevel.ADVISORY:
                    yield {
                        "type": "advisory",
                        "tool": tool_name,
                        "reason": guardrail.reason,
                        "details": guardrail.details,
                    }
                    logger.warning(f"Advisory guardrail: {tool_name} — {guardrail.reason}")
                    # esegui normalmente (cade nel blocco di esecuzione sotto)

                # ── SOFT: pausa e attesa approvazione HITL ────────────────────
                if guardrail.level == GuardrailLevel.SOFT:
                    action_id = str(uuid.uuid4())[:8]
                    event = asyncio.Event()
                    _hitl_store[action_id] = {
                        "event": event,
                        "approved": None,
                        "session_id": session_id,
                        "tool": tool_name,
                        "args": tc["args"],
                        "reason": guardrail.reason,
                        "details": guardrail.details,
                    }

                    # Notifica frontend via SSE
                    yield {
                        "type": "hitl_required",
                        "action_id": action_id,
                        "tool": tool_name,
                        "args": tc["args"],
                        "reason": guardrail.reason,
                        "details": guardrail.details,
                    }

                    # Notifica anche via WebSocket (se connesso)
                    await _notify_ws(session_id, {
                        "type": "hitl_required",
                        "action_id": action_id,
                        "tool": tool_name,
                        "args": tc["args"],
                        "reason": guardrail.reason,
                        "details": guardrail.details,
                    })

                    # Attendi decisione umana
                    try:
                        await asyncio.wait_for(event.wait(), timeout=settings.HITL_TIMEOUT)
                    except asyncio.TimeoutError:
                        yield {
                            "type": "hitl_timeout",
                            "action_id": action_id,
                            "tool": tool_name,
                        }
                        result = f"OPERAZIONE SCADUTA: l'approvazione per '{tool_name}' non è arrivata in tempo ({settings.HITL_TIMEOUT}s)."
                        tool_messages.append(ToolMessage(content=result, tool_call_id=tc["id"]))
                        continue

                    approved = _hitl_store[action_id]["approved"]

                    if not approved:
                        yield {
                            "type": "hitl_rejected",
                            "action_id": action_id,
                            "tool": tool_name,
                        }
                        await _notify_ws(session_id, {
                            "type": "hitl_rejected",
                            "action_id": action_id,
                        })
                        result = f"OPERAZIONE RIFIUTATA dall'operatore: {guardrail.reason}."
                        tool_messages.append(ToolMessage(content=result, tool_call_id=tc["id"]))
                        continue

                    # Approvato: notifica e procedi all'esecuzione
                    yield {
                        "type": "hitl_approved",
                        "action_id": action_id,
                        "tool": tool_name,
                    }
                    await _notify_ws(session_id, {
                        "type": "hitl_approved",
                        "action_id": action_id,
                    })

                # ── Esecuzione tool (SAFE / ADVISORY approvato / SOFT approvato) ──
                result = await self._execute_tool(tc)
                yield {
                    "type": "tool_done",
                    "tool": tool_name,
                    "args": tc["args"],
                    "result": result[:800],
                    "iteration": iteration,
                }
                tool_messages.append(ToolMessage(content=result, tool_call_id=tc["id"]))

            messages.extend(tool_messages)

        # ── Risposta finale ────────────────────────────────────────────────────
        elapsed_ms = int((time.time() - start_time) * 1000)
        final_text = self._extract_text(response) if response else ""

        yield {
            "type": "complete",
            "answer": final_text,
            "session_id": session_id,
            "elapsed_ms": elapsed_ms,
            "success": bool(final_text),
        }
