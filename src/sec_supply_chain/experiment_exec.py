"""Phase 4 gated execution for Experiments A (T0–T3) and C baselines."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sec_supply_chain.budget import BudgetLedger, DuplicateRunError, RunStatus
from sec_supply_chain.config import AppConfig, read_prompt
from sec_supply_chain.corpus import load_required_evidence_blocks
from sec_supply_chain.retrieval import retrieve_for_questions
from sec_supply_chain.runner import RunnerError, execute_reserved, plan_and_reserve
from sec_supply_chain.schemas import ClosedBenchmarkResponse
from sec_supply_chain.tokenization import estimate_tokens

PHASE5_ORDER: list[tuple[str, str, str]] = [
    # (stage_id, experiment, condition)
    ("A_T0", "A", "T0"),
    ("C_oracle", "C", "oracle"),
    ("C_retrieval", "C", "retrieval"),
    ("C_no_evidence", "C", "no_evidence"),
    ("A_T1", "A", "T1"),
    ("A_T2", "A", "T2"),
    ("A_T3", "A", "T3"),
]

SCHEMA_HINT = """{
  "answers": [
    {
      "question_id": "A01",
      "answerability": "answerable|partially_answerable|ambiguous|contradictory|insufficient_evidence",
      "answer": "string",
      "confidence": 0.0,
      "claims": [
        {
          "claim_id": "A01-C01",
          "statement": "string",
          "evidence_class": "direct|corroborated|deduced|inferred|hypothesis|unresolved|contradicted",
          "evidence": [{"block_id": "D_...:P0001", "quote": "short verbatim"}],
          "rationale": "string",
          "assumptions": [],
          "counterevidence": []
        }
      ],
      "calculations": [],
      "limitations": [],
      "missing_evidence": []
    }
  ]
}"""


@dataclass(frozen=True)
class OperatorLiveConfirm:
    free_window_accepted: bool
    approve_plan: bool
    autotopup: str
    balance_usd: str | None
    notes: str = ""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load_plan(cfg: AppConfig, plan_hash: str) -> dict[str, Any]:
    plans_dir = cfg.repo_root / "runs" / "plans"
    short = plan_hash[:16]
    candidates = [
        plans_dir / f"pilot_{short}.json",
        plans_dir / "latest_pilot_plan.json",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        plan = json.loads(path.read_text(encoding="utf-8"))
        if plan.get("plan_hash") == plan_hash or plan.get("plan_hash", "").startswith(short):
            if plan.get("plan_hash") != plan_hash:
                raise RunnerError(
                    f"Plan hash mismatch: requested {plan_hash}, found {plan.get('plan_hash')}"
                )
            return plan
    # Fall back: scan
    for path in plans_dir.glob("pilot_*.json"):
        plan = json.loads(path.read_text(encoding="utf-8"))
        if plan.get("plan_hash") == plan_hash:
            return plan
    raise RunnerError(f"No plan found for hash {plan_hash}")


def write_plan_approval(cfg: AppConfig, plan: dict[str, Any], confirm: OperatorLiveConfirm) -> Path:
    out = cfg.repo_root / "runs" / "plans" / f"approved_{plan['plan_hash'][:16]}.json"
    payload = {
        "plan_hash": plan["plan_hash"],
        "approved_at_utc": utc_now(),
        "free_until_utc": plan.get("free_until_utc"),
        "operator": {
            "free_window_accepted": confirm.free_window_accepted,
            "approve_plan": confirm.approve_plan,
            "autotopup": confirm.autotopup,
            "balance_usd": confirm.balance_usd,
            "notes": confirm.notes,
        },
        "scope": [s for s, _, _ in PHASE5_ORDER],
    }
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return out


def load_closed_questions(cfg: AppConfig) -> list[dict[str, str]]:
    path = cfg.repo_root / "benchmarks" / "questions" / "closed_a.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        {"question_id": q["question_id"], "prompt": q["prompt"], "category": q.get("category", "")}
        for q in data["questions"]
    ]


def _prompt_hash(cfg: AppConfig) -> str:
    parts = [
        read_prompt("system.txt", repo_root=cfg.repo_root),
        read_prompt("closed_tasks.txt", repo_root=cfg.repo_root),
    ]
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_dilution_manifest(cfg: AppConfig, tier: str, layout: str) -> dict[str, Any]:
    path = cfg.repo_root / "data" / "corpora" / "dilution" / tier / f"manifest_L{layout}.json"
    if not path.is_file():
        raise RunnerError(f"Missing corpus manifest: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def build_task_text(
    cfg: AppConfig,
    *,
    questions: list[dict[str, str]],
    condition_label: str,
    corpus_note: str | None = None,
) -> str:
    """Instructions + questions + schema (no filing body)."""
    closed = read_prompt("closed_tasks.txt", repo_root=cfg.repo_root)
    q_blob = json.dumps(
        [{"question_id": q["question_id"], "prompt": q["prompt"]} for q in questions],
        indent=2,
    )
    note = corpus_note or (
        "The filing corpus is attached as an uploaded file (input_file). "
        "Use only that file plus this message."
    )
    return (
        f"{closed.strip()}\n\n"
        f"## Condition\n{condition_label}\n\n"
        f"## Corpus attachment\n{note}\n\n"
        f"## Questions\n{q_blob}\n\n"
        f"## Response JSON contract (illustrative shape)\n{SCHEMA_HINT}\n"
    )


def build_closed_payload(
    cfg: AppConfig,
    *,
    corpus_text: str,
    questions: list[dict[str, str]],
    condition_label: str,
) -> str:
    closed = read_prompt("closed_tasks.txt", repo_root=cfg.repo_root)
    q_blob = json.dumps(
        [{"question_id": q["question_id"], "prompt": q["prompt"]} for q in questions],
        indent=2,
    )
    return (
        f"{closed.strip()}\n\n"
        f"## Condition\n{condition_label}\n\n"
        f"## Questions\n{q_blob}\n\n"
        f"## Response JSON contract (illustrative shape)\n{SCHEMA_HINT}\n\n"
        f"## Corpus\n{corpus_text if corpus_text.strip() else '[EMPTY_CORPUS]'}\n"
    )


def build_oracle_corpus(cfg: AppConfig) -> tuple[str, dict[str, Any]]:
    bundle = load_required_evidence_blocks(cfg)
    meta = {
        "mode": "oracle_required_blocks",
        "block_ids": bundle["block_ids"],
        "tokens_uplifted": bundle["tokens_uplifted"],
        "required_accessions": bundle["required_accessions"],
    }
    return bundle["body"], meta


def build_retrieval_corpus(cfg: AppConfig, questions: list[dict[str, str]]) -> tuple[str, dict[str, Any]]:
    t3 = load_dilution_manifest(cfg, "T3", "A")
    corpus_id = t3["corpus_id"]
    pack = retrieve_for_questions(
        cfg,
        corpus_id=corpus_id,
        questions=questions,
        per_question_quota=8,
        total_input_cap=int((cfg.experiments.get("c") or {}).get("retrieval_input_cap") or 64_000),
    )
    # Rebuild ordered unique passages from per_question lists
    seen: set[str] = set()
    ordered: list[dict[str, Any]] = []
    for qid in [q["question_id"] for q in questions]:
        for item in pack["per_question"].get(qid, []):
            if item["block_id"] in seen:
                continue
            seen.add(item["block_id"])
            ordered.append(item)
    body_parts = [
        f'<BLOCK id="{it["block_id"]}" ticker="{it.get("ticker")}" score="{it.get("score")}">\n'
        f'{it["text"]}\n</BLOCK>'
        for it in ordered
    ]
    body = "\n\n".join(body_parts)
    return body, pack


def _normalize_closed_payload(data: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Deterministic alias recovery; never invents missing answers/content."""
    notes: list[str] = []
    answers = data.get("answers")
    if not isinstance(answers, list):
        return data, notes
    fixed: list[Any] = []
    for ans in answers:
        if not isinstance(ans, dict):
            fixed.append(ans)
            continue
        a = dict(ans)
        calcs = a.get("calculations")
        if isinstance(calcs, list):
            new_calcs = []
            for calc in calcs:
                if not isinstance(calc, dict):
                    new_calcs.append(calc)
                    continue
                c = dict(calc)
                if "expression" not in c and "formula" in c:
                    c["expression"] = c.pop("formula")
                    notes.append("calc.formula->expression")
                inputs = c.get("inputs")
                if isinstance(inputs, list):
                    new_inputs = []
                    for inp in inputs:
                        if not isinstance(inp, dict):
                            new_inputs.append(inp)
                            continue
                        i = dict(inp)
                        if "source_block_id" not in i and "source_id" in i:
                            i["source_block_id"] = i.pop("source_id")
                            notes.append("input.source_id->source_block_id")
                        if "name" not in i:
                            i["name"] = str(i.get("label") or i.get("source_block_id") or "input")
                            notes.append("input.name_defaulted")
                        if "value" not in i:
                            i["value"] = str(i.get("amount") or "")
                            notes.append("input.value_defaulted")
                        new_inputs.append(i)
                    c["inputs"] = new_inputs
                new_calcs.append(c)
            a["calculations"] = new_calcs
        claims = a.get("claims")
        if isinstance(claims, list):
            new_claims = []
            for claim in claims:
                if not isinstance(claim, dict):
                    new_claims.append(claim)
                    continue
                cl = dict(claim)
                for key in ("counterevidence", "evidence"):
                    items = cl.get(key)
                    if not isinstance(items, list):
                        continue
                    new_items = []
                    for item in items:
                        if isinstance(item, dict):
                            new_items.append(item)
                        elif isinstance(item, str):
                            new_items.append({"block_id": "UNSTRUCTURED", "quote": item})
                            notes.append(f"{key}.string->pointer")
                        else:
                            new_items.append(item)
                    cl[key] = new_items
                new_claims.append(cl)
            a["claims"] = new_claims
        fixed.append(a)
    out = dict(data)
    out["answers"] = fixed
    return out, notes


def parse_closed_response(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {
            "parse_ok": False,
            "error": "empty_output",
            "answers": [],
            "missing_ids": [],
            "duplicate_ids": [],
        }
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        # Attempt to extract outermost JSON object
        m = re.search(r"\{.*\}", text, flags=re.S)
        if not m:
            return {
                "parse_ok": False,
                "error": f"json_decode:{exc}",
                "answers": [],
                "missing_ids": [],
                "duplicate_ids": [],
            }
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError as exc2:
            return {
                "parse_ok": False,
                "error": f"json_decode:{exc2}",
                "answers": [],
                "missing_ids": [],
                "duplicate_ids": [],
            }
    if not isinstance(data, dict):
        return {
            "parse_ok": False,
            "error": "root_not_object",
            "answers": [],
            "missing_ids": [],
            "duplicate_ids": [],
        }
    recovered = False
    recovery_notes: list[str] = []
    try:
        model = ClosedBenchmarkResponse.model_validate(data)
    except Exception:
        data, recovery_notes = _normalize_closed_payload(data)
        recovered = bool(recovery_notes)
        try:
            model = ClosedBenchmarkResponse.model_validate(data)
        except Exception as exc:  # noqa: BLE001
            answers = data.get("answers") if isinstance(data, dict) else []
            ids = [a.get("question_id") for a in answers or [] if isinstance(a, dict)]
            expected = {f"A{i:02d}" for i in range(1, 17)}
            missing = sorted(expected - {i for i in ids if i})
            # Coverage-first soft accept: keep raw answers when IDs are complete.
            coverage_ok = not missing and len(ids) == 16 and len(set(ids)) == 16
            return {
                "parse_ok": coverage_ok,
                "error": None if coverage_ok else f"schema:{exc}",
                "answers": answers if isinstance(answers, list) else [],
                "missing_ids": missing,
                "duplicate_ids": [],
                "schema_ok": False,
                "syntax_recovered": recovered,
                "recovery_notes": sorted(set(recovery_notes))[:20],
            }
    answers = [a.model_dump(mode="json") for a in model.answers]
    ids = [a["question_id"] for a in answers]
    expected = {f"A{i:02d}" for i in range(1, 17)}
    missing = sorted(expected - set(ids))
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    return {
        "parse_ok": not missing and not dupes,
        "error": None if (not missing and not dupes) else "coverage",
        "answers": answers,
        "missing_ids": missing,
        "duplicate_ids": dupes,
        "schema_ok": True,
        "syntax_recovered": recovered,
        "recovery_notes": sorted(set(recovery_notes))[:20],
    }


def _jobs_for_stage(stage_id: str, experiment: str, condition: str) -> list[dict[str, str]]:
    if experiment == "A":
        return [
            {"stage_id": stage_id, "experiment": experiment, "condition": condition, "layout": "A"},
            {"stage_id": stage_id, "experiment": experiment, "condition": condition, "layout": "B"},
        ]
    return [
        {"stage_id": stage_id, "experiment": experiment, "condition": condition, "layout": "R1"},
        {"stage_id": stage_id, "experiment": experiment, "condition": condition, "layout": "R2"},
    ]


def _prepare_job_input(
    cfg: AppConfig,
    job: dict[str, str],
    questions: list[dict[str, str]],
    *,
    corpus_input_mode: str = "inline",
) -> tuple[str, dict[str, Any], int, Path | None]:
    """Return (task_or_inline_payload, meta, estimated_tokens, corpus_path_for_upload)."""
    exp = job["experiment"]
    cond = job["condition"]
    layout = job["layout"]
    meta: dict[str, Any] = {
        "experiment": exp,
        "condition": cond,
        "layout": layout,
        "corpus_input_mode": corpus_input_mode,
    }
    corpus_path: Path | None = None
    if exp == "A":
        man = load_dilution_manifest(cfg, cond, layout)
        text_path = cfg.repo_root / man["corpus_text_path"]
        meta.update(
            {
                "corpus_id": man["corpus_id"],
                "serialization_hash": man.get("serialization_hash"),
                "estimated_input_tokens_manifest": man.get("estimated_input_tokens"),
                "tickers": man.get("tickers"),
                "corpus_text_path": man["corpus_text_path"],
            }
        )
        if corpus_input_mode == "file":
            corpus_path = text_path
            corpus = text_path.read_text(encoding="utf-8", errors="replace")
            payload = build_task_text(
                cfg,
                questions=questions,
                condition_label=f"A/{cond}/L{layout}",
            )
            # Estimate as if corpus were inline (file tokens still count as input).
            inline_equiv = build_closed_payload(
                cfg,
                corpus_text=corpus,
                questions=questions,
                condition_label=f"A/{cond}/L{layout}",
            )
            estimate_basis = inline_equiv
        else:
            corpus = text_path.read_text(encoding="utf-8", errors="replace")
            payload = build_closed_payload(
                cfg,
                corpus_text=corpus,
                questions=questions,
                condition_label=f"A/{cond}/L{layout}",
            )
            estimate_basis = payload
    elif cond == "oracle":
        corpus, ometa = build_oracle_corpus(cfg)
        meta.update(ometa)
        payload = build_closed_payload(
            cfg, corpus_text=corpus, questions=questions, condition_label="C/oracle"
        )
        estimate_basis = payload
    elif cond == "retrieval":
        corpus, rmeta = build_retrieval_corpus(cfg, questions)
        meta.update(rmeta)
        payload = build_closed_payload(
            cfg, corpus_text=corpus, questions=questions, condition_label="C/retrieval_bm25"
        )
        estimate_basis = payload
    elif cond == "no_evidence":
        meta["mode"] = "no_evidence"
        payload = build_closed_payload(
            cfg, corpus_text="", questions=questions, condition_label="C/no_evidence"
        )
        estimate_basis = payload
    else:
        raise RunnerError(f"Unknown condition {cond}")

    instructions = read_prompt("system.txt", repo_root=cfg.repo_root)
    full = instructions + "\n" + estimate_basis
    local_tokens = estimate_tokens(full, encoding_name=cfg.context.tokenizer_proxy)
    estimated = int(local_tokens * (1 + cfg.context.initial_estimation_uplift)) + 256
    meta["local_input_tokens"] = local_tokens
    meta["prompt_hash"] = _prompt_hash(cfg)
    # Hash includes mode so file-backed retries do not collide with inline run IDs.
    meta["input_hash"] = _sha256_text(f"mode={corpus_input_mode}\n" + full)
    return payload, meta, estimated, corpus_path


def _artifact_paths(cfg: AppConfig, run_id: str) -> dict[str, Path]:
    req = cfg.repo_root / "runs" / "requests" / f"{run_id}.json"
    resp = cfg.repo_root / "runs" / "responses" / f"{run_id}.json"
    tel = cfg.repo_root / "runs" / "telemetry" / f"{run_id}.json"
    for p in (req.parent, resp.parent, tel.parent):
        p.mkdir(parents=True, exist_ok=True)
    return {"request": req, "response": resp, "telemetry": tel}


def execute_phase5(
    cfg: AppConfig,
    ledger: BudgetLedger,
    *,
    plan_hash: str,
    live: bool,
    confirm: OperatorLiveConfirm | None = None,
    stages: list[str] | None = None,
    corpus_input_mode: str = "inline",
) -> dict[str, Any]:
    if corpus_input_mode not in {"inline", "file"}:
        raise RunnerError("corpus_input_mode must be 'inline' or 'file'")
    plan = load_plan(cfg, plan_hash)
    if live:
        if confirm is None or not confirm.approve_plan or not confirm.free_window_accepted:
            raise RunnerError(
                "Live run requires --confirm-approve-plan and --confirm-free-window accepted"
            )
        approval_path = write_plan_approval(cfg, plan, confirm)
    else:
        approval_path = None

    allowed = {s for s, _, _ in PHASE5_ORDER}
    selected_stages = stages or [s for s, _, _ in PHASE5_ORDER]
    for s in selected_stages:
        if s not in allowed:
            raise RunnerError(f"Stage {s} not in Phase 5 scope {sorted(allowed)}")

    questions = load_closed_questions(cfg)
    results: list[dict[str, Any]] = []
    uploaded_files: dict[str, str] = {}  # corpus path -> file_id

    for stage_id, experiment, condition in PHASE5_ORDER:
        if stage_id not in selected_stages:
            continue
        for job in _jobs_for_stage(stage_id, experiment, condition):
            payload, meta, estimated, corpus_path = _prepare_job_input(
                cfg, job, questions, corpus_input_mode=corpus_input_mode
            )
            layout = job["layout"]
            inference_config = (
                f"model={cfg.provider.model};effort={cfg.provider.reasoning_effort};"
                f"max_out={cfg.provider.max_output_tokens};schema=closed_v1;"
                f"corpus_input={corpus_input_mode}"
            )
            from sec_supply_chain.budget import make_run_id

            attempt = 1
            while True:
                attempt_cfg = (
                    inference_config if attempt == 1 else f"{inference_config};attempt={attempt}"
                )
                run_id = make_run_id(
                    model=cfg.provider.model,
                    input_hash=meta["input_hash"],
                    prompt_version=meta["prompt_hash"][:16],
                    experiment=f"{experiment}_{condition}",
                    layout_or_replicate=layout,
                    inference_config=attempt_cfg,
                )
                existing = ledger.get_run(run_id)
                if existing is None:
                    inference_config = attempt_cfg
                    break
                if existing["status"] == RunStatus.COMPLETED.value:
                    results.append(
                        {
                            "stage_id": stage_id,
                            "run_id": run_id,
                            "layout": layout,
                            "status": "skipped_existing",
                            "ledger_status": existing["status"],
                        }
                    )
                    run_id = ""
                    break
                if existing["status"] in {
                    RunStatus.SUBMITTED.value,
                    RunStatus.RESERVED.value,
                    RunStatus.UNKNOWN_CHARGE.value,
                }:
                    results.append(
                        {
                            "stage_id": stage_id,
                            "run_id": run_id,
                            "layout": layout,
                            "status": "blocked_existing",
                            "ledger_status": existing["status"],
                        }
                    )
                    run_id = ""
                    break
                # rejected/reconciled/planned without success → new attempt id
                attempt += 1
                if attempt > 12:
                    raise RunnerError(f"Too many failed attempts for {stage_id}/{layout}")
            if not run_id:
                continue
            meta["attempt"] = attempt

            paths = _artifact_paths(cfg, run_id)
            request_doc = {
                "run_id": run_id,
                "plan_hash": plan_hash,
                "stage_id": stage_id,
                "created_at_utc": utc_now(),
                "live": live,
                "meta": meta,
                "estimated_input_tokens": estimated,
                "instructions_prompt": "system.txt",
                "payload_sha256": _sha256_text(payload),
                "payload_chars": len(payload),
                "corpus_input_mode": corpus_input_mode,
            }
            payload_path = paths["request"].with_suffix(".payload.txt")
            payload_path.write_text(payload, encoding="utf-8")
            request_doc["payload_path"] = str(payload_path.relative_to(cfg.repo_root))
            if corpus_path is not None:
                request_doc["corpus_upload_path"] = str(corpus_path.relative_to(cfg.repo_root))
            paths["request"].write_text(json.dumps(request_doc, indent=2) + "\n", encoding="utf-8")

            if not live:
                results.append(
                    {
                        "stage_id": stage_id,
                        "run_id": run_id,
                        "layout": layout,
                        "status": "planned_dry_run",
                        "estimated_input_tokens": estimated,
                        "local_input_tokens": meta["local_input_tokens"],
                        "corpus_id": meta.get("corpus_id"),
                        "corpus_input_mode": corpus_input_mode,
                    }
                )
                continue

            try:
                planned = plan_and_reserve(
                    cfg,
                    ledger,
                    experiment=f"{experiment}_{condition}",
                    input_hash=meta["input_hash"],
                    prompt_version=meta["prompt_hash"][:16],
                    layout_or_replicate=layout,
                    inference_config=inference_config,
                    estimated_input_tokens=estimated,
                    is_preflight=False,
                    plan_hash=plan_hash,
                    live=True,
                )
            except DuplicateRunError:
                row = ledger.get_run(run_id)
                if row and row["status"] == RunStatus.PLANNED.value:
                    ledger.reserve(run_id)
                    planned_run_id = run_id
                else:
                    results.append(
                        {
                            "stage_id": stage_id,
                            "run_id": run_id,
                            "layout": layout,
                            "status": "skipped_existing",
                            "ledger_status": row["status"] if row else "missing",
                        }
                    )
                    continue
            else:
                planned_run_id = planned.run_id

            api_input: str | list[Any] = payload
            if corpus_input_mode == "file" and corpus_path is not None:
                from sec_supply_chain.subq_client import (
                    make_client,
                    upload_assistants_file,
                    wait_file_processed,
                )

                key = str(corpus_path.resolve())
                if key not in uploaded_files:
                    client = make_client(cfg.provider)
                    uploaded = upload_assistants_file(
                        client,
                        corpus_path,
                        filename=f"{stage_id}_{layout}_{corpus_path.name}",
                    )
                    file_id = str(uploaded["id"])
                    wait_file_processed(client, file_id)
                    uploaded_files[key] = file_id
                    # Persist upload map for cleanup/debug
                    map_path = cfg.repo_root / "runs" / "telemetry" / "uploaded_files.json"
                    map_path.parent.mkdir(parents=True, exist_ok=True)
                    prior = {}
                    if map_path.is_file():
                        prior = json.loads(map_path.read_text(encoding="utf-8"))
                    prior[key] = {
                        "file_id": file_id,
                        "uploaded_at_utc": utc_now(),
                        "bytes": uploaded.get("bytes"),
                        "filename": uploaded.get("filename"),
                        "status": uploaded.get("status"),
                    }
                    map_path.write_text(json.dumps(prior, indent=2) + "\n", encoding="utf-8")
                file_id = uploaded_files[key]
                meta["file_id"] = file_id
                request_doc["file_id"] = file_id
                paths["request"].write_text(
                    json.dumps(request_doc, indent=2) + "\n", encoding="utf-8"
                )
                api_input = [
                    {"type": "input_file", "file_id": file_id},
                    {"type": "input_text", "text": payload},
                ]

            transport = execute_reserved(
                cfg,
                ledger,
                run_id=planned_run_id,
                instructions=read_prompt("system.txt", repo_root=cfg.repo_root),
                payload=api_input,
                live=True,
            )
            parsed = parse_closed_response(getattr(transport, "output_text", None))
            response_doc = {
                "run_id": planned_run_id,
                "plan_hash": plan_hash,
                "stage_id": stage_id,
                "layout": layout,
                "completed_at_utc": utc_now(),
                "response_id": getattr(transport, "response_id", None),
                "input_tokens": getattr(transport, "input_tokens", None),
                "output_tokens": getattr(transport, "output_tokens", None),
                "reasoning_tokens": getattr(transport, "reasoning_tokens", None),
                "incomplete": getattr(transport, "incomplete", True),
                "error": getattr(transport, "error", None),
                "parse": {k: v for k, v in parsed.items() if k != "answers"},
                "answers": parsed.get("answers") or [],
                "raw_output_path": str(
                    (cfg.repo_root / "runs" / "responses" / f"{planned_run_id}.raw.txt").relative_to(
                        cfg.repo_root
                    )
                ),
            }
            raw_path = cfg.repo_root / "runs" / "responses" / f"{planned_run_id}.raw.txt"
            raw_path.write_text(getattr(transport, "output_text", None) or "", encoding="utf-8")
            paths["response"].write_text(json.dumps(response_doc, indent=2) + "\n", encoding="utf-8")
            tel = {
                "run_id": planned_run_id,
                "stage_id": stage_id,
                "layout": layout,
                "plan_hash": plan_hash,
                "meta": meta,
                "tokens": {
                    "estimated": estimated,
                    "local": meta["local_input_tokens"],
                    "provider_input": response_doc["input_tokens"],
                    "provider_output": response_doc["output_tokens"],
                    "reasoning": response_doc["reasoning_tokens"],
                },
                "parse_ok": parsed.get("parse_ok"),
                "incomplete": response_doc["incomplete"],
                "error": response_doc["error"],
            }
            paths["telemetry"].write_text(json.dumps(tel, indent=2) + "\n", encoding="utf-8")
            results.append(
                {
                    "stage_id": stage_id,
                    "run_id": planned_run_id,
                    "layout": layout,
                    "status": "completed" if not response_doc["error"] else "completed_with_error",
                    "parse_ok": parsed.get("parse_ok"),
                    "input_tokens": response_doc["input_tokens"],
                    "output_tokens": response_doc["output_tokens"],
                    "incomplete": response_doc["incomplete"],
                    "error": response_doc["error"],
                    "missing_ids": parsed.get("missing_ids"),
                }
            )

            # Halt on unknown_charge
            if ledger.has_unresolved_unknown_charges():
                return {
                    "status": "halted_unknown_charge",
                    "plan_hash": plan_hash,
                    "approval_path": str(approval_path) if approval_path else None,
                    "results": results,
                }

    summary = {
        "status": "ok",
        "plan_hash": plan_hash,
        "live": live,
        "approval_path": str(approval_path) if approval_path else None,
        "prompt_hash": _prompt_hash(cfg),
        "result_count": len(results),
        "results": results,
        "budget": ledger.status_report(),
    }
    out = cfg.repo_root / "runs" / "telemetry" / f"phase5_summary_{plan_hash[:16]}.json"
    out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    summary["summary_path"] = str(out)
    return summary


def partial_evaluate_phase5(cfg: AppConfig, plan_hash: str) -> dict[str, Any]:
    """Lightweight offline checks on executed Phase 5 responses."""
    gold = json.loads(
        (cfg.repo_root / "benchmarks" / "gold" / "closed_a_gold.json").read_text(encoding="utf-8")
    )
    gold_by_id = {a["question_id"]: a for a in gold["answers"]}
    resp_dir = cfg.repo_root / "runs" / "responses"
    rows = []
    for path in sorted(resp_dir.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("plan_hash") != plan_hash:
            continue
        answers = {a.get("question_id"): a for a in doc.get("answers") or []}
        a15 = answers.get("A15", {})
        a16 = answers.get("A16", {})
        rows.append(
            {
                "run_id": doc.get("run_id"),
                "stage_id": doc.get("stage_id"),
                "layout": doc.get("layout"),
                "parse_ok": (doc.get("parse") or {}).get("parse_ok"),
                "schema_ok": (doc.get("parse") or {}).get("schema_ok"),
                "missing_ids": (doc.get("parse") or {}).get("missing_ids"),
                "answer_count": len(answers),
                "a15_answerability": a15.get("answerability"),
                "a16_answerability": a16.get("answerability"),
                "a15_gold": gold_by_id["A15"]["answerability"],
                "a16_gold": gold_by_id["A16"]["answerability"],
                "a15_match": a15.get("answerability") == gold_by_id["A15"]["answerability"],
                "a16_match": a16.get("answerability") == gold_by_id["A16"]["answerability"],
                "incomplete": doc.get("incomplete"),
                "error": doc.get("error"),
                "input_tokens": doc.get("input_tokens"),
                "output_tokens": doc.get("output_tokens"),
            }
        )
    report = {
        "plan_hash": plan_hash,
        "evaluated_runs": len(rows),
        "parse_ok_count": sum(1 for r in rows if r.get("parse_ok")),
        "a15_match_count": sum(1 for r in rows if r.get("a15_match")),
        "a16_match_count": sum(1 for r in rows if r.get("a16_match")),
        "rows": rows,
    }
    out = cfg.repo_root / "reports" / f"phase5_partial_eval_{plan_hash[:16]}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    report["path"] = str(out)
    return report
