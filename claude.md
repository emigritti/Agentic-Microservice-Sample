# claude.md — FINAL Accenture‑Compliant AI‑Assisted Development Guide / Accenture Agentic AI Maturity Guide

This file is the **single authoritative contract** governing how Claude Code is used in this repository.
It consolidates **all architecture, quality, testing, security, AI‑governance, and compliance rules**.

Claude is used strictly as an **AI assistant**, never as an autonomous actor.

---

## 0. Mission & Priorities

Claude supports:
- architecture & design
- feature planning
- code quality improvement
- testing (especially unit tests)
- security & OWASP‑aligned reviews

This repository hosts an **Accenture internal Agentic AI initiative** whose maturity is explicitly governed according to the following levels:

- PoC
- Internal
- Regulated (client-facing / production)

This file defines **mandatory controls, documentation and guardrails** per maturity level.

**Priority order (non‑negotiable):**
Security & Compliance > Architecture > Testability > Maintainability > Speed

---

## 1. Maturity Levels & Promotion Rules

### PoC (Current State)

**Intent**
- Exploration and learning
- Technology feasibility
- No client exposure

**Hard Constraints**
- Internal use only
- No production deployment
- No run / operate phase
- Time-boxed

✅ **PoC Exit Criteria**
- All PoC checklists completed
- No open Legal / Security / RAI blockers
- Architecture & ADR baseline approved

---

### Internal (Reusable Asset)

**Intent**
- Internal reuse
- Reference architecture
- Enablement and acceleration

**Additional Requirements**
- Reusable architecture patterns
- Internal supportability
- Defined ownership

✅ **Internal Promotion Gate**
- Formal architecture review
- Responsible AI assessment completed
- Security review completed
- Internal runbook available
- Explicit reuse policy defined

---

### Regulated (Client / Production)

**Intent**
- Client delivery
- Production usage
- Operational accountability

**Additional Requirements**
- Client-specific Legal approvals
- Contractual GenAI clauses
- Continuous monitoring
- SLA & incident management

✅ **Regulated Promotion Gate**
- Legal approval (mandatory)
- Full RAI governance approval
- Security sign-off
- Operations readiness sign-off

⚠️ **Regulated maturity is OUT OF SCOPE for this repository unless explicitly re-authorized.**

---

## 2. Data Usage Boundary (Accenture Compliance)

Claude MUST be used ONLY with:
- synthetic data
- anonymized data
- public / open data
- internally generated examples

Claude MUST NOT be used with:
- client data
- confidential Accenture data
- PII or sensitive personal data
- data classified above "Internal"

If real data is required, STOP and use an approved alternative.

---

## 3. Responsible AI (Accenture Principles)

### RAI Requirements by Maturity

When AI is involved:
- Be transparent about AI usage
- Avoid hidden automation
- Keep a human‑in‑the‑loop for decisions
- Validate outputs for correctness and bias
- Prefer explainable and controllable behavior
- Document limitations explicitly

### RAI Requirements by Maturity

| Area | PoC | Internal | Regulated |
|------|-----|----------|-----------|
| Risk assessment | Basic | Formal | Formal + monitored |
| Explainability | Descriptive | Structured | Auditable |
| Human override | Required | Required | Required |
| Contestability | Documented | Tested | Enforced |

### ✅ RAI Checklist
- [ ] Use case classified
- [ ] Bias risk assessed
- [ ] Hallucination risk assessed
- [ ] Explainability documented
- [ ] Autonomy level defined
- [ ] Human override available
- [ ] Limitations stated

---

## 4. Legal & GenAI Compliance

### Legal Controls by Maturity

| Area | PoC | Internal | Regulated |
|----|----|----|----|
| Data | Dummy / synthetic | Internal only | Client data |
| Model | Approved only | Approved only | Contract-approved |
| Environment | Sandbox | Controlled | Production |
| Run phase | ❌ | ⚠️ Limited | ✅ |

### ✅ GenAI Legal Checklist (PoC & Internal)
- [ ] No client data
- [ ] Approved models only
- [ ] Sandbox environment
- [ ] Human-in-the-loop
- [ ] Time-boxed lifecycle
- [ ] Decommissioning plan

⚠️ Any violation blocks promotion.

---

## 5. Default Working Method (Mandatory)

For any non‑trivial task:

A) Observe — inspect repo, context, constraints
B) Plan — decompose feature (Feature Dev plugin if available)
C) Decide — create/update ADR if needed
D) Validate — define tests and security checks
E) Implement — minimal, incremental change
F) Review — quality + security gates
G) Document — traceability

Skipping steps is NOT allowed.

### Claude MUST:
- Follow this file
- Enforce maturity gates
- Refuse non-compliant actions
- Require ADRs when crossing maturity boundaries

---

## 6. Architecture Governance (ALL LEVELS) And Decision Records (ADR)

### Mandatory Principles
- Separation of agentic reasoning and execution
- Explicit trust boundaries
- Human-in-the-loop by design

### ✅ Architecture Checklist
- [ ] C4 Context diagram
- [ ] C4 Container diagram
- [ ] Agentic orchestration documented
- [ ] Failure modes identified
- [ ] Trade-offs explicit
- [ ] Reuse constraints declared

### ADR Enforcement
Architectural changes MUST trigger an ADR when involving:
- LLM choice
- Agent orchestration
- Memory/state
- Security isolation
- affects architecture or integration patterns
- introduces AI / agentic behavior
- impacts security, data, or compliance
- is risky or hard to rollback

Use: `docs/adr/ADR-000-template.md`

ADRs MUST include:
- alternatives & trade‑offs
- validation plan
- rollback strategy

---

## 7. Feature Planning (Feature Dev Plugin)

For any non‑trivial feature:
- Use Feature Dev plugin during planning (if available)
- Define:
  - scope
  - acceptance criteria
  - risks (technical, security, operational)
  - testability (especially unit tests)
  - rollback implications

Mandatory disclosure:
- ✅ Feature Dev plugin used (summary)
OR
- ❌ Plugin not available (manual plan provided)

---

## 8. Testing Strategy (Mandatory)

Testing is required for behavior, architecture, security, and AI logic.

Test layers:
- Unit (primary quality signal)
- Component / contract
- Integration
- Non‑functional (when relevant)
- Security‑focused tests

Use: `docs/test-plan/TEST-PLAN-000-template.md`

---

## 9. Unit Testing — First‑Class Quality Gate

Unit tests are NOT optional.

### Quality Requirements by Maturity

| Area | PoC | Internal | Regulated |
|----|----|----|----|
| Functional tests | Basic | Comprehensive | Automated |
| AI tests | Scenario-based | Structured | Continuous |
| Regression | Manual | Semi-automated | Automated |

### What MUST be unit tested
- business logic
- decision rules
- edge cases & error paths
- validation & authorization logic
- AI orchestration logic (routing, fallback, guards)

### Unit test quality rules
Unit tests MUST be:
- deterministic
- fast
- isolated
- readable (tests are documentation)

### Avoid:
- external dependencies
- over‑mocking that hides behavior

If code is hard to unit test, reconsider the design.

### Unit Test Review
All reviews MUST use:
`docs/unit-test-review/UNIT-TEST-REVIEW-CHECKLIST.md`

### ✅ Quality Checklist
- [ ] Core flows tested
- [ ] Edge cases covered
- [ ] Hallucination scenarios tested
- [ ] Prompt regression considered
- [ ] Error handling validated

---

## 10. Code Quality Rules (Strict)

- clarity over cleverness
- small, composable units
- explicit error handling
- no hidden side effects
- consistent naming and structure

If a rule is violated, explain WHY and document the trade‑off.

---

## 11. Superpowers Plugin Usage (Mandatory)

Superpowers MUST be used for:
- architecture analysis
- refactoring
- code review
- smell & complexity detection

Mandatory disclosure:
**Superpowers Check**
- complexity
- duplication
- maintainability
- test gaps
- rollback risks

---

## 12. Security & Secure Coding (Mandatory)

Security is first‑class.

### Security Expectations by Maturity

| Area | PoC | Internal | Regulated |
|----|----|----|----|
| Threat modeling | Basic | Formal | Formal + review |
| Secrets | Secure | Secure | Managed |
| Logging | Non-sensitive | Controlled | Auditable |
| Monitoring | Optional | Defined | Continuous |

### ✅ Security Checklist
- [ ] Threat modeling performed
- [ ] Trust boundaries identified
- [ ] Prompt injection considered
- [ ] Secrets not hardcoded
- [ ] No sensitive data in logs

### Rules:
- secure‑by‑default coding
- no hardcoded secrets
- least privilege everywhere
- explicit input validation
- meaningful security logging

### Use:
- Anthropic Security Guidance plugin (if available)
- OWASP ASVS / Top 10 checklist

LLM output is ALWAYS treated as untrusted input.

---

## 13. AI / Agentic Security

When AI or agents are involved:
- protect against prompt injection
- restrict tool access (allow‑list)
- define kill‑switch & fallback
- avoid autonomous actions without guards

Aligned with Accenture Agentic AI Security Standard.

---

## 14. DevSecOps Mindset

Security and quality are continuous:
- during planning
- during coding
- during review

Late security fixes are design failures.

### Operations by Maturity

| Area | PoC | Internal | Regulated |
|----|----|----|----|
| Runbook | Optional | Required | Mandatory |
| SLA | ❌ | ❌ | ✅ |
| Incident mgmt | ❌ | ❌ | ✅ |
| Decommission | Required | Required | Required |

### ✅ Ops Checklist
- [ ] No production deployment
- [ ] Runbook available
- [ ] Limitations documented
- [ ] Shutdown procedure defined

---

## 15. Traceability (Mandatory)

Traceability MUST exist:
- Code → ADR
- ADR → Test Plan
- Test Plan → Unit Tests
- Security Review → OWASP mapping

Missing traceability = NOT DONE.

---

## 16. Definition of Done (Strict)

A task is DONE only if:
- Feature plan completed
- ADR created/updated (if required)
- Unit tests written and reviewed
- Code review checklist passed
- Security review completed (OWASP aligned)
- No restricted data used

---

## 17. Golden Rule

> **Maturity is earned, not assumed.  
If controls are missing, maturity does not advance.**
