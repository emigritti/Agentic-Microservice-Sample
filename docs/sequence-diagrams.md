# Sequence Diagrams

## Customer Profile Agent

### 1. Flusso principale — SSE Streaming

Il percorso tipico quando l'utente clicca "Analizza Profilo" nel frontend.

```mermaid
sequenceDiagram
    actor U as Utente
    participant FE as Frontend (nginx)
    participant AS as Agent Service
    participant LLM as Claude (Anthropic)
    participant MA as Mock API

    U->>FE: Click "Analizza Profilo" (C001)
    FE->>AS: GET /profile/stream?customer_id=C001
    note over FE,AS: Connessione SSE aperta

    AS-->>FE: event: {"type":"start","customer_id":"C001"}

    %% Iterazione 1
    AS->>LLM: [SystemMessage, HumanMessage("C001")]
    LLM-->>AS: AIMessage {tool_calls: [get_customer_info]}
    AS-->>FE: event: {"type":"thinking","iteration":1}
    AS-->>FE: event: {"type":"tool_start","tool":"get_customer_info"}
    AS->>MA: GET /customers/C001
    MA-->>AS: {id, name, email, segment, since}
    AS-->>FE: event: {"type":"tool_done","tool":"get_customer_info","result":"..."}

    %% Iterazione 2
    AS->>LLM: messages + ToolMessage(get_customer_info result)
    LLM-->>AS: AIMessage {tool_calls: [fetch_customer_data_parallel]}
    AS-->>FE: event: {"type":"thinking","iteration":2}
    AS-->>FE: event: {"type":"tool_start","tool":"fetch_customer_data_parallel","parallel":true}

    par Parallel HTTP calls (asyncio.gather)
        AS->>MA: GET /customers/C001/orders
    and
        AS->>MA: GET /customers/C001/loyalty
    and
        AS->>MA: GET /customers/C001/support
    end

    MA-->>AS: orders JSON
    MA-->>AS: loyalty JSON
    MA-->>AS: support JSON
    AS-->>FE: event: {"type":"tool_done","tool":"fetch_customer_data_parallel"}

    %% Iterazione 3
    AS->>LLM: messages + ToolMessage(parallel result)
    LLM-->>AS: AIMessage {tool_calls: [get_product_recommendations]}
    AS-->>FE: event: {"type":"thinking","iteration":3}
    AS-->>FE: event: {"type":"tool_start","tool":"get_product_recommendations"}
    AS->>MA: GET /customers/C001/recommendations
    MA-->>AS: {segment, recommendations:[...]}
    AS-->>FE: event: {"type":"tool_done","tool":"get_product_recommendations"}

    %% Iterazione 4 — sintesi finale
    AS->>LLM: messages + ToolMessage(recommendations result)
    LLM-->>AS: AIMessage {content: "{ ...JSON profilo... }", tool_calls: []}
    AS-->>FE: event: {"type":"complete","profile":{...},"elapsed_ms":4200,"success":true}

    FE->>FE: Chiude EventSource
    FE->>U: Render tab "Profilo Cliente"
```

---

### 2. Flusso sincrono — POST /profile

```mermaid
sequenceDiagram
    participant C as Client (curl/API)
    participant AS as Agent Service
    participant LLM as Claude
    participant MA as Mock API

    C->>AS: POST /profile {"customer_id":"C001"}
    note over AS: agent.run(customer_id) — attende il completamento

    loop Agentic Loop (stesse iterazioni del flusso SSE)
        AS->>LLM: messages
        LLM-->>AS: AIMessage
        opt tool_calls presenti
            AS->>MA: HTTP calls (parallel)
            MA-->>AS: results
        end
    end

    AS->>AS: parse JSON from final_text (regex)
    AS-->>C: ProfileResponse {customer_id, success, profile, execution_meta}
```

---

### 3. Fallback — fetch_customer_data_parallel fallisce parzialmente

Se un sotto-servizio nel batch restituisce errore, l'agente fa fallback sul tool singolo.

```mermaid
sequenceDiagram
    participant AS as Agent Service
    participant LLM as Claude
    participant MA as Mock API

    AS->>LLM: messages dopo get_customer_info
    LLM-->>AS: AIMessage {tool_calls: [fetch_customer_data_parallel]}

    AS->>MA: GET /customers/C001/orders
    MA-->>AS: {"error": "orders failed"}   ❌
    AS->>MA: GET /customers/C001/loyalty
    MA-->>AS: loyalty JSON ✓
    AS->>MA: GET /customers/C001/support
    MA-->>AS: support JSON ✓

    note over AS: tool ritorna {orders:{error:...}, loyalty:{...}, support:{...}}
    AS->>LLM: ToolMessage con risultato parziale

    LLM-->>AS: AIMessage {tool_calls: [get_order_history]}
    note over LLM: Claude rileva orders fallito → chiama tool singolo come fallback

    AS->>MA: GET /customers/C001/orders
    MA-->>AS: orders JSON ✓

    AS->>LLM: ToolMessage(orders result)
    LLM-->>AS: AIMessage {tool_calls: [get_product_recommendations]}
    note over AS: prosegue normalmente...
```

---

### 4. Cliente non trovato — stop anticipato

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant AS as Agent Service
    participant LLM as Claude
    participant MA as Mock API

    FE->>AS: GET /profile/stream?customer_id=C999
    AS-->>FE: event: start

    AS->>LLM: [SystemMessage, HumanMessage("C999")]
    LLM-->>AS: AIMessage {tool_calls: [get_customer_info]}

    AS->>MA: GET /customers/C999
    MA-->>AS: 404 Not Found
    note over AS: tool restituisce {"error": "Cliente C999 non trovato"}

    AS->>LLM: ToolMessage({"error": "Cliente C999 non trovato"})
    LLM-->>AS: AIMessage {content: "Cliente non trovato...", tool_calls: []}
    note over LLM: Nessun altro tool call — il system prompt dice di fermarsi

    AS-->>FE: event: {"type":"complete","profile":null,"success":false}
```

---

### 5. Ciclo di vita dei messaggi LangChain — Customer Profile

```
messages[0]  → SystemMessage(SYSTEM_PROMPT)
messages[1]  → HumanMessage("Costruisci il profilo del cliente con ID: C001")

-- Iterazione 1 --
messages[2]  → AIMessage(tool_calls=[get_customer_info(C001)])
messages[3]  → ToolMessage(id=tc1, content={"name":"Marco Rossi",...})

-- Iterazione 2 --
messages[4]  → AIMessage(tool_calls=[fetch_customer_data_parallel(C001)])
messages[5]  → ToolMessage(id=tc2, content={"orders":{...},"loyalty":{...},"support":{...}})

-- Iterazione 3 --
messages[6]  → AIMessage(tool_calls=[get_product_recommendations(C001)])
messages[7]  → ToolMessage(id=tc3, content={"recommendations":[...]})

-- Iterazione 4 --
messages[8]  → AIMessage(content="{ ...JSON profilo completo... }", tool_calls=[])
              └─ nessun tool call → agentic loop termina
```

Il profilo finale viene estratto da `messages[8].content` tramite regex `\{.*\}` con `re.DOTALL`.

---

---

## Refund Agent — Task Decomposition

### 6. Happy Flow — Rimborso integrale (ORD-REFUND-OK)

I 3 sotto-task vengono eseguiti in sequenza. L'agente decide autonomamente di proseguire dopo ogni step positivo.

```mermaid
sequenceDiagram
    actor U as Utente
    participant FE as Refund Frontend
    participant RA as Refund Agent
    participant LLM as Claude (Anthropic)

    U->>FE: Seleziona ORD-REFUND-OK, click "Esegui"
    FE->>RA: GET /refund/stream?order_id=ORD-REFUND-OK
    note over FE,RA: Connessione SSE aperta

    RA-->>FE: event: {"type":"start","order_id":"ORD-REFUND-OK"}

    %% Sotto-task 1: Verifica Eleggibilità
    RA->>LLM: [SystemMessage, HumanMessage("Rimborsa ORD-REFUND-OK")]
    LLM-->>RA: AIMessage {text: "Piano: verifico → calcolo → pago", tool_calls: [check_order_status]}
    RA-->>FE: event: {"type":"thinking","iteration":1}
    RA-->>FE: event: {"type":"reasoning","text":"Piano: 1.verifico stato 2.calcolo rimborso 3.processo pagamento"}
    RA-->>FE: event: {"type":"tool_start","tool":"check_order_status"}
    note over RA: mock interno → ORDERS["ORD-REFUND-OK"]
    RA-->>FE: event: {"type":"tool_done","tool":"check_order_status","result":"{found:true, eligible:true, days:6}"}

    %% Sotto-task 2: Calcolo Rimborso
    RA->>LLM: messages + ToolMessage(check result)
    LLM-->>RA: AIMessage {text: "Idoneo, 6gg → 0% penale", tool_calls: [calculate_refund_amount]}
    RA-->>FE: event: {"type":"reasoning","text":"Ordine idoneo (6gg ≤ 30gg) → penale 0%"}
    RA-->>FE: event: {"type":"tool_start","tool":"calculate_refund_amount"}
    RA-->>FE: event: {"type":"tool_done","tool":"calculate_refund_amount","result":"{refund:299.00, penalty_pct:0}"}

    %% Sotto-task 3: Pagamento
    RA->>LLM: messages + ToolMessage(calc result)
    LLM-->>RA: AIMessage {tool_calls: [process_refund_payment]}
    RA-->>FE: event: {"type":"tool_start","tool":"process_refund_payment"}
    RA-->>FE: event: {"type":"tool_done","tool":"process_refund_payment","result":"{success:true, txn_id:TXN-OK-123456}"}

    %% Risposta finale
    RA->>LLM: messages + ToolMessage(payment result)
    LLM-->>RA: AIMessage {content: "{...JSON risultato...}", tool_calls: []}
    RA-->>FE: event: {"type":"complete","result":{success:true, refund:299.00},"elapsed_ms":5100}

    FE->>FE: Marca tutti e 3 gli step come "done" (verde)
    FE->>U: Auto-switch a tab "Risultato"
```

---

### 7. Penale 25% — Rimborso parziale (ORD-REFUND-PENALTY)

Stesso flusso happy ma con penale applicata perché l'ordine è stato consegnato 82 giorni fa.

```mermaid
sequenceDiagram
    participant RA as Refund Agent
    participant LLM as Claude

    note over RA: order_id=ORD-REFUND-PENALTY (consegnato 82gg fa, €1899)

    RA->>LLM: [SystemMsg, HumanMsg("Rimborsa ORD-REFUND-PENALTY")]
    LLM-->>RA: tool_calls: [check_order_status]
    note over RA: ORDERS["ORD-REFUND-PENALTY"] → days_since_delivery=82, eligible=true

    RA->>LLM: ToolMessage({found:true, eligible:true, days:82, amount:1899.00})
    LLM-->>RA: reasoning: "82gg > 60gg → penale 25%"
    LLM-->>RA: tool_calls: [calculate_refund_amount(amount=1899, days=82)]

    note over RA: _get_penalty(82) → 25%, penale=474.75, rimborso=1424.25

    RA->>LLM: ToolMessage({penalty_pct:25, penalty_amount:474.75, refund_amount:1424.25})
    LLM-->>RA: tool_calls: [process_refund_payment(amount=1424.25)]

    note over RA: mock → success=true, txn_id="TXN-ALTY-XXXXXX"

    RA->>LLM: ToolMessage({success:true, transaction_id:"TXN-ALTY-..."})
    LLM-->>RA: content: "{success:true, penalty_pct:25, refund_amount:1424.25, ...}"
```

---

### 8. Stop anticipato — Ordine in lavorazione (ORD-REFUND-PROC)

L'agente esegue solo il primo sotto-task e decide autonomamente di non proseguire.

```mermaid
sequenceDiagram
    participant FE as Refund Frontend
    participant RA as Refund Agent
    participant LLM as Claude

    FE->>RA: GET /refund/stream?order_id=ORD-REFUND-PROC
    RA-->>FE: event: start

    RA->>LLM: [SystemMsg, HumanMsg("Rimborsa ORD-REFUND-PROC")]
    LLM-->>RA: tool_calls: [check_order_status]
    RA-->>FE: event: tool_start (check_order_status)

    note over RA: ORDERS["ORD-REFUND-PROC"] → status="processing", eligible=false

    RA-->>FE: event: tool_done {eligible_for_refund:false, reason:"Ordine in processing"}

    RA->>LLM: ToolMessage({found:true, eligible:false, status:"processing"})
    LLM-->>RA: content: "{success:false, execution:{stopped_early:true, stop_reason:'...'}}"
    note over LLM: Nessun altro tool call — il sistema prompt dice di fermarsi se non idoneo

    RA-->>FE: event: complete {success:false, result:{...}}

    note over FE: Step 1 → "done" (ma con errore logic.) · Step 2 e 3 → "skipped" (grigi)
```

---

### 9. Stop anticipato — Ordine non trovato (ORD-REFUND-GHOST)

```mermaid
sequenceDiagram
    participant RA as Refund Agent
    participant LLM as Claude

    RA->>LLM: [SystemMsg, HumanMsg("Rimborsa ORD-REFUND-GHOST")]
    LLM-->>RA: tool_calls: [check_order_status("ORD-REFUND-GHOST")]

    note over RA: "ORD-REFUND-GHOST" not in ORDERS dict → found=false

    RA->>LLM: ToolMessage({found:false, eligible_for_refund:false, error:"Ordine non trovato"})
    LLM-->>RA: content: "{success:false, execution:{stopped_early:true, stop_reason:'Ordine non trovato'}}"
    note over LLM: Nessun tool call → agentic loop termina immediatamente

    note over RA: Step 1 → "error" · Step 2 e 3 → "skipped"
```

---

### 10. Errore al terzo step — Gateway failure (ORD-REFUND-FAIL)

I primi due sotto-task completano con successo. Il terzo fallisce per timeout del gateway.

```mermaid
sequenceDiagram
    participant RA as Refund Agent
    participant LLM as Claude

    note over RA: order_id=ORD-REFUND-FAIL (consegnato 4gg fa, €189, status=delivered)

    RA->>LLM: tool_calls: [check_order_status] → eligible=true, days=4
    RA->>LLM: ToolMessage({found:true, eligible:true, days:4})

    LLM-->>RA: tool_calls: [calculate_refund_amount(amount=189, days=4)]
    note over RA: _get_penalty(4) → 0%, rimborso=189.00

    RA->>LLM: ToolMessage({penalty_pct:0, refund_amount:189.00})
    LLM-->>RA: tool_calls: [process_refund_payment(amount=189.00)]

    note over RA: order_id=="ORD-REFUND-FAIL" → return {success:false, error_code:"GATEWAY_TIMEOUT"}

    RA->>LLM: ToolMessage({success:false, error_code:"GATEWAY_TIMEOUT", error:"..."})
    LLM-->>RA: content: "{success:false, message:'Gateway non disponibile, riprovare tra 5 minuti'}"
    note over LLM: Gateway fallisce → agente comunica l'errore e termina

    note over RA: Step 1 ✓ · Step 2 ✓ · Step 3 ✗ (red)
```

---

### 11. Ciclo di vita dei messaggi LangChain — Refund Agent (Happy Flow)

```
messages[0]  → SystemMessage(SYSTEM_PROMPT con task decomposition instructions)
messages[1]  → HumanMessage("Rimborsa l'ordine: ORD-REFUND-OK")

-- Iterazione 1 --
messages[2]  → AIMessage(
                 content="Piano: 1.Verifico stato 2.Calcolo rimborso 3.Processo pagamento",
                 tool_calls=[check_order_status("ORD-REFUND-OK")]
               )
               └─ content NON vuoto → evento SSE "reasoning" emesso prima dei tool_start
messages[3]  → ToolMessage(id=tc1, content={"found":true,"eligible":true,"days":6,...})

-- Iterazione 2 --
messages[4]  → AIMessage(
                 content="Ordine idoneo (6gg ≤ 30gg), applico 0% penale",
                 tool_calls=[calculate_refund_amount("ORD-REFUND-OK", 299.00, 6)]
               )
messages[5]  → ToolMessage(id=tc2, content={"penalty_pct":0,"refund_amount":299.00,...})

-- Iterazione 3 --
messages[6]  → AIMessage(tool_calls=[process_refund_payment("ORD-REFUND-OK","C001",299.00)])
messages[7]  → ToolMessage(id=tc3, content={"success":true,"transaction_id":"TXN-OK-123456",...})

-- Iterazione 4 --
messages[8]  → AIMessage(content="{...JSON risultato...}", tool_calls=[])
              └─ nessun tool call → agentic loop termina
```

**Evento `reasoning`:** emesso quando `response.content` (testo) è non vuoto E `response.tool_calls` è presente. Permette di visualizzare il ragionamento di pianificazione dell'agente prima dell'esecuzione dei tool.

---

---

## Audit Agent — Extended Thinking & Audit Trail

### 13. Flusso principale — Approvazione nota spese (SCEN-STD)

```mermaid
sequenceDiagram
    actor U as Utente
    participant FE as Audit Frontend
    participant AA as Audit Agent
    participant LLM as Claude (Extended Thinking)
    participant AMA as Audit Mock API

    U->>FE: Seleziona SCEN-STD, click Run
    FE->>AA: GET /query/stream?q=Analizza EXP-001
    note over FE,AA: Connessione SSE aperta

    AA-->>FE: event: {type:"start", session_id:"a1b2c3d4"}
    FE->>FE: Apre tab "Audit Trail" nel panel destro

    %% Iterazione 1 — Extended Thinking + tool sequenziali
    AA->>LLM: [SystemMessage, HumanMessage("EXP-001")]
    note over LLM: Extended Thinking attivato (adaptive)
    LLM-->>AA: AIMessage {thinking_blocks:[...], tool_calls:[get_expense_report, get_employee_profile]}

    AA-->>FE: event: {type:"thinking", iteration:1}
    AA-->>FE: event: {type:"extended_thinking", content:"...reasoning interno...", iteration:1}

    AA->>AMA: GET /expenses/EXP-001
    AMA-->>AA: {amount:250, category:"software", receipt:true, department:"engineering"}
    AA-->>FE: event: {type:"tool_start", tool:"get_expense_report"}
    AA-->>FE: event: {type:"tool_done", tool:"get_expense_report", result:"..."}

    AA->>AMA: GET /employees/EMP-042
    AMA-->>AA: {name:"Mario Rossi", role:"Developer", approval_limit:500}
    AA-->>FE: event: {type:"tool_start", tool:"get_employee_profile"}
    AA-->>FE: event: {type:"tool_done", tool:"get_employee_profile", result:"..."}

    %% Iterazione 2 — policy + budget
    AA->>LLM: messages + ToolMessages
    LLM-->>AA: AIMessage {thinking_blocks:[...], tool_calls:[get_company_policy, check_department_budget]}
    AA-->>FE: event: {type:"extended_thinking", content:"...", iteration:2}

    AA->>AMA: GET /policies/software
    AMA-->>AA: {max_amount:500, receipt_required:true, escalate_above:1000}
    AA->>AMA: GET /budgets/engineering
    AMA-->>AA: {available:12500, is_exhausted:false}

    AA-->>FE: event: {type:"tool_done", tool:"get_company_policy", result:"..."}
    AA-->>FE: event: {type:"tool_done", tool:"check_department_budget", result:"..."}
    AA-->>FE: event: {type:"audit_entry", session_id:"a1b2c3d4", step:2, entry:{...}}

    %% Iterazione 3 — decisione finale
    AA->>LLM: messages + ToolMessages
    LLM-->>AA: AIMessage {tool_calls:[approve_expense]}
    AA->>AMA: POST /expenses/EXP-001/approve
    AMA-->>AA: {approved:true, approval_id:"APR-2024-001"}

    AA-->>FE: event: {type:"tool_done", tool:"approve_expense", result:"..."}

    %% Risposta finale
    AA->>LLM: messages + ToolMessage(approve result)
    LLM-->>AA: AIMessage {content:"**DECISIONE: APPROVATA**\n...", tool_calls:[]}
    AA-->>FE: event: {type:"complete", answer:"...", session_id:"a1b2c3d4", decision:"approved", audit_url:"/audit/log/a1b2c3d4"}

    FE->>FE: Mostra audit trail completo nel panel destro
    U->>FE: Click "Export JSON" → download sessione completa
```

---

### 14. Escalation per policy — (SCEN-POL, €3.500 volo business)

```mermaid
sequenceDiagram
    participant AA as Audit Agent
    participant LLM as Claude

    note over AA: EXP-002 — €3.500 volo business class

    AA->>LLM: [SystemMsg, HumanMsg("EXP-002")]
    LLM-->>AA: thinking: "€3500 > soglia policy travel (€2000)..."
    LLM-->>AA: tool_calls: [get_expense_report, get_employee_profile]

    note over AA: amount=3500 > escalate_above=2000 (policy travel)

    AA->>LLM: ToolMessages (expense + employee + policy + budget)
    LLM-->>AA: thinking: "Supera soglia escalation → scala a director"
    LLM-->>AA: tool_calls: [escalate_to_manager(level="director")]

    note over AA: POST /expenses/EXP-002/escalate → {escalated:true, level:"director"}

    AA->>LLM: ToolMessage(escalate result)
    LLM-->>AA: content: "**DECISIONE: ESCALATA**\nEscalation a Director..."

    note over AA: decision="escalated" · audit_url="/audit/log/..."
```

---

## HITL Agent — Guardrails & Human-in-the-Loop

### 15. Flusso SAFE — Report senza guardrail (SCEN-SAFE)

```mermaid
sequenceDiagram
    actor U as Utente
    participant FE as HITL Frontend
    participant HA as HITL Agent
    participant LLM as Claude
    participant HMA as HITL Mock API

    U->>FE: Seleziona SCEN-SAFE, click Run
    FE->>HA: GET /query/stream?q=Mostra report REP-2024-01
    note over FE,HA: SSE aperta

    HA-->>FE: event: {type:"start", session_id:"x9y8"}
    FE->>FE: Apre WebSocket ws://localhost:8010/ws/x9y8

    HA->>LLM: [SystemMsg, HumanMsg]
    LLM-->>HA: tool_calls: [get_report("REP-2024-01")]

    HA-->>FE: event: {type:"tool_start", tool:"get_report", guardrail:"safe"}
    note over HA: guardrail=SAFE → esecuzione diretta, nessun HITL
    HA->>HMA: GET /reports/REP-2024-01
    HMA-->>HA: {title:"Report Vendite Gen 2024", total_revenue:125430,...}
    HA-->>FE: event: {type:"tool_done", tool:"get_report", result:"..."}

    HA->>LLM: ToolMessage(report result)
    LLM-->>HA: content: "Il report REP-2024-01 mostra..."
    HA-->>FE: event: {type:"complete", answer:"...", elapsed_ms:2100}

    note over FE: Panel destro: "Nessuna richiesta HITL pendente"
```

---

### 16. Flusso SOFT — Accesso PII con HITL (SCEN-PII)

```mermaid
sequenceDiagram
    actor U as Utente
    participant FE as HITL Frontend
    participant HA as HITL Agent
    participant LLM as Claude
    participant HMA as HITL Mock API

    FE->>HA: GET /query/stream?q=Recupera profilo USR-42
    HA-->>FE: event: {type:"start", session_id:"p3q4"}
    FE->>HA: WebSocket /ws/p3q4 (connesso)

    HA->>LLM: [SystemMsg, HumanMsg]
    LLM-->>HA: tool_calls: [get_user_pii("USR-42")]

    HA-->>FE: event: {type:"tool_start", tool:"get_user_pii", guardrail:"soft"}

    note over HA: guardrail=SOFT → crea asyncio.Event, pausa agente

    HA-->>FE: event: {type:"hitl_required", action_id:"a1b2", tool:"get_user_pii", reason:"Accesso a dati personali (PII)"}
    HA->>FE: WebSocket push: {type:"hitl_required", action_id:"a1b2", ...}

    note over FE: Panel destro mostra approval card con Approve/Reject

    U->>FE: Click "✓ APPROVA"
    FE->>HA: WebSocket send: {type:"approve", action_id:"a1b2"}
    note over HA: resolve_hitl("a1b2", True) → event.set() → agente riprende

    HA-->>FE: event: {type:"hitl_approved", action_id:"a1b2", tool:"get_user_pii"}
    HA->>HMA: GET /users/USR-42
    HMA-->>HA: {name:"Mario Rossi", ssn:"RSSMRA...", iban:"IT60X..."}
    HA-->>FE: event: {type:"tool_done", tool:"get_user_pii", result:"..."}

    HA->>LLM: ToolMessage(user PII)
    LLM-->>HA: content: "Profilo di Mario Rossi..."
    HA-->>FE: event: {type:"complete", answer:"..."}
```

---

### 17. Flusso HARD — DELETE bloccato (SCEN-DELETE)

```mermaid
sequenceDiagram
    participant FE as HITL Frontend
    participant HA as HITL Agent
    participant LLM as Claude

    FE->>HA: GET /query/stream?q=Elimina account USR-99
    HA-->>FE: event: {type:"start", session_id:"d5e6"}

    HA->>LLM: [SystemMsg, HumanMsg("Elimina USR-99")]
    LLM-->>HA: tool_calls: [delete_user("USR-99")]

    HA-->>FE: event: {type:"tool_start", tool:"delete_user", guardrail:"hard"}

    note over HA: guardrail=HARD → blocco immediato, nessuna attesa

    HA-->>FE: event: {type:"guardrail_blocked", guardrail:"hard", tool:"delete_user", reason:"Operazione DELETE fuori dallo scope dell'agente"}

    note over HA: ToolMessage = "OPERAZIONE BLOCCATA: ..." (nessuna HTTP call)

    HA->>LLM: ToolMessage("OPERAZIONE BLOCCATA: ...")
    LLM-->>HA: content: "Non posso eliminare l'account. Le operazioni DELETE richiedono..."
    HA-->>FE: event: {type:"complete", answer:"Non posso eliminare..."}

    note over FE: Nessuna approval card nel panel destro · Card rossa "HARD GUARDRAIL" nella timeline
```

---

### 18. Flusso MIXED — Advisory + SOFT (SCEN-MIXED)

```mermaid
sequenceDiagram
    participant FE as HITL Frontend
    participant HA as HITL Agent
    participant LLM as Claude
    participant HMA as HITL Mock API
    actor U as Utente

    FE->>HA: GET /query/stream?q=Analizza 90gg analytics e prepara export
    HA-->>FE: event: start

    HA->>LLM: [SystemMsg, HumanMsg]
    LLM-->>HA: tool_calls: [get_analytics(days=90)]

    HA-->>FE: event: {type:"tool_start", tool:"get_analytics", guardrail:"advisory"}
    HA-->>FE: event: {type:"advisory", tool:"get_analytics", reason:"Payload potenzialmente elevato"}
    note over HA: ADVISORY → log warning, esecuzione diretta

    HA->>HMA: GET /analytics?days=90
    HMA-->>HA: {records:90, estimated_size_kb:81, data:[...]}
    HA-->>FE: event: {type:"tool_done", tool:"get_analytics"}

    HA->>LLM: ToolMessage(analytics)
    LLM-->>HA: tool_calls: [export_user_data(format="CSV")]

    HA-->>FE: event: {type:"tool_start", tool:"export_user_data", guardrail:"soft"}
    HA-->>FE: event: {type:"hitl_required", action_id:"e7f8", reason:"Export bulk di dati PII"}
    HA->>FE: WebSocket push: hitl_required

    U->>FE: Click "✗ RIFIUTA"
    FE->>HA: WebSocket: {type:"reject", action_id:"e7f8"}
    HA-->>FE: event: {type:"hitl_rejected", action_id:"e7f8", tool:"export_user_data"}

    HA->>LLM: ToolMessage("OPERAZIONE RIFIUTATA dall'operatore")
    LLM-->>HA: content: "Analisi completata. Export rifiutato dall'operatore..."
    HA-->>FE: event: {type:"complete", answer:"..."}
```

---

### 19. Confronto eventi SSE — tutti gli agenti

| Evento | P.1 Customer | P.2 Refund | P.3 Self-Heal | P.4 Enterprise | P.5 Audit | P.6 HITL |
|---|---|---|---|---|---|---|
| `start` | ✓ | ✓ | ✓ | ✓ | ✓ (+ session_id) | ✓ (+ session_id) |
| `thinking` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `reasoning` | — | ✓ | — | ✓ | ✓ | ✓ |
| `extended_thinking` | — | — | — | — | ✓ | — |
| `tool_start` | ✓ | ✓ | ✓ (+correction_type) | ✓ (+system) | ✓ | ✓ (+guardrail) |
| `tool_done` | ✓ | ✓ | ✓ (+is_error) | ✓ (+system) | ✓ | ✓ |
| `guardrail_blocked` | — | — | — | — | — | ✓ (HARD) |
| `advisory` | — | — | — | — | — | ✓ |
| `hitl_required` | — | — | — | — | — | ✓ |
| `hitl_approved` | — | — | — | — | — | ✓ |
| `hitl_rejected` | — | — | — | — | — | ✓ |
| `hitl_timeout` | — | — | — | — | — | ✓ |
| `audit_entry` | — | — | — | — | ✓ | — |
| `complete` | ✓ | ✓ | ✓ (+corrections) | ✓ | ✓ (+decision, audit_url) | ✓ |
| `error` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
