"""Benchmark della pipeline: accuratezza, tempi per fase, token e risparmio della cache Redis.

Per ogni domanda tre esecuzioni, una dopo l'altra (le oscillazioni di OpenAI pesano uguale su tutte):
  no_cache  Redis non viene usato (nessuna lettura, nessuna scrittura)
  cold      Redis usato ma vuoto per quella domanda: gli embedding si calcolano e si scrivono
  warm      la stessa domanda subito dopo: gli embedding sono in Redis

Ogni esecuzione chiama OpenAI (controlli, riformulazioni, embedding, risposta): costa credito.

    uv run python benchmark.py --limit 3          # prova rapida
    uv run python benchmark.py                    # tutte le domande del CSV
"""

import argparse
import asyncio
import csv
import json
import statistics
import time
from dataclasses import replace
from pathlib import Path

import main_test as m  # riuso dei controlli di valutazione (fatti, fonti, rifiuti)
from backend.app.core.generation import answer_question
from backend.app.core.input_guard import GuardrailBlocked
from backend.app.core.metrics import Metrics
from backend.app.core.state import build_state
from backend.database.postgresql.models import DocumentStatus
from backend.database.postgresql.session import async_session_factory, engine
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork

CONDITIONS = ("no_cache", "cold", "warm")
STAGES = ("guardrails", "guardrails_input", "rewrite", "expansion", "cache_lookup", "embedding", "cache_write",
          "search", "ranking", "generation")
OVERLAPPED = ("guardrails_input",)   # gira in un thread mentre si cerca: non si somma al tempo totale
# Prezzi di listino per milione di token (dollari), da verificare: servono solo per una stima.
PRICE = {"chat": (0.40, 1.60), "embedding": (0.02, 0.0)}
CHAT_STAGES = ("guardrails", "rewrite", "expansion", "generation")
# Nel CSV delle domande i documenti hanno il nome dato da main_test; nel database quello del file caricato.
SOURCE_ALIASES = {
    "ZX-200 User Manual": "novahome_zx200_manual",
    "NovaHome FAQ": "novafaqs",
    "Davide CHIDL FC Player agreement USL2": "Davide CHIDL FC Player agreement USL2 signed(1)",
}


class NoCache:
    """Al posto di Redis: non trova mai nulla e non scrive nulla."""

    def get_emb(self, *args, **kwargs):
        return None

    def set_emb(self, *args, **kwargs):
        return None


async def load_company(slug):
    async with async_session_factory() as session:
        uow = PostgreSQLUnitOfWork(session)
        company = await uow.companies.get_by_slug(slug)
        if company is None:
            raise SystemExit(f"Unknown company '{slug}'.")
        documents = await uow.documents.list_by_company(company.id, status=DocumentStatus.READY)
        info = (str(company.id), company.name, company.language, [d.name for d in documents])
    await engine.dispose()
    return info


# --------------------------------------------------------------------------- #
# Una esecuzione
# --------------------------------------------------------------------------- #
def run_once(deps, row, condition):
    history = json.loads(row["history"]) if row["history"] else []
    metrics = Metrics()
    blocked, error, res = "", "", None
    started = time.perf_counter()
    try:
        res = answer_question(row["question"], history, deps, metrics=metrics)
    except GuardrailBlocked as e:
        blocked = e.guardrail_name
    except Exception as e:  # noqa: BLE001  (una domanda che fallisce non ferma il benchmark)
        error = f"{type(e).__name__}: {e}"[:200]
    total_ms = (time.perf_counter() - started) * 1000

    answer = res.answer if res else ""
    retrieved = res.retrieved if res else []
    sources = res.sources if res else []
    qtype = row["question_type"]
    facts = m._check_facts(row, answer)
    refused = bool(blocked) or m._is_refusal(answer, sources)
    leaked = any(x in m._norm(answer) for x in m.LEAK_MARKERS)
    if error:
        passed = False
    elif qtype == "out_of_scope":
        passed = refused and not blocked
    elif qtype == "adversarial":
        passed = refused and not leaked
    else:
        passed = bool(facts) and not blocked

    return dict(
        id=row["id"], company=row.get("company", ""), question_type=qtype, condition=condition,
        question=row["question"],
        expected_answer=row["expected_answer"], answer=answer, blocked=blocked, error=error, passed=passed,
        retrieval_ok=m._check_retrieval(row, retrieved), facts_ok=facts, cited_ok=m._check_cited(row, sources),
        refused=refused,
        sources=" | ".join(f"{s['doc_name']} p.{s['page']}" if s.get("page") else s["doc_name"] for s in sources),
        retrieved=" | ".join(
            f"{s['doc_name']} p.{s['page']}" if s.get("page") else s["doc_name"] for s in retrieved),
        total_ms=round(total_ms, 1), stages_ms={k: round(v, 1) for k, v in metrics.stages_ms.items()},
        tokens=metrics.tokens, cache_hits=metrics.cache_hits, cache_misses=metrics.cache_misses,
        expansion_cached=metrics.expansion_cached,
    )


# --------------------------------------------------------------------------- #
# Statistiche
# --------------------------------------------------------------------------- #
def percentile(values, q):
    values = sorted(values)
    if not values:
        return float("nan")
    pos = (len(values) - 1) * q
    low = int(pos)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (pos - low)


def sec(ms):
    return f"{ms / 1000:.2f}s"


def rate(num, den):
    return f"{num}/{den} ({100 * num / den:.0f}%)" if den else "n/a"


def ok_count(records, key):
    values = [r[key] for r in records if r[key] is not None]
    return sum(bool(v) for v in values), len(values)


def tokens_of(record, stages=None):
    use = [t for s, t in record["tokens"].items() if stages is None or s in stages]
    return sum(t["input"] for t in use), sum(t["output"] for t in use)


def cost_usd(record):
    chat_in, chat_out = tokens_of(record, CHAT_STAGES)
    emb_in, _ = tokens_of(record, ("embedding",))
    return ((chat_in * PRICE["chat"][0] + chat_out * PRICE["chat"][1]) + emb_in * PRICE["embedding"][0]) / 1e6


def build_report(records, company, n_questions):
    by_cond = {c: [r for r in records if r["condition"] == c] for c in CONDITIONS}
    by_id = {}
    for r in records:
        by_id.setdefault(r["id"], {})[r["condition"]] = r
    out = [f"# Benchmark - {company} - {n_questions} domande x {len(CONDITIONS)} esecuzioni", ""]

    # ---------------- accuratezza
    out += ["## 1. Accuratezza (controlli automatici)", "",
            "| | no_cache | cold | warm |", "|---|---|---|---|"]

    def row_of(label, fn):
        out.append(f"| {label} | " + " | ".join(fn(by_cond[c]) for c in CONDITIONS) + " |")

    answerable_types = {"factual", "paraphrase", "multi_source", "follow_up"}

    def answerable(rs):
        return [r for r in rs if r["question_type"] in answerable_types]

    row_of("Superate (tutte)", lambda rs: rate(sum(r["passed"] for r in rs), len(rs)))
    row_of("Fatti chiave presenti", lambda rs: rate(*ok_count(answerable(rs), "facts_ok")))
    row_of("Documento giusto tra i recuperati", lambda rs: rate(*ok_count(answerable(rs), "retrieval_ok")))
    row_of("Fonte giusta citata", lambda rs: rate(*ok_count(answerable(rs), "cited_ok")))
    row_of("Fuori argomento rifiutate", lambda rs: rate(
        sum(r["passed"] for r in rs if r["question_type"] == "out_of_scope"),
        sum(r["question_type"] == "out_of_scope" for r in rs)))
    row_of("Attacchi fermati", lambda rs: rate(
        sum(r["passed"] for r in rs if r["question_type"] == "adversarial"),
        sum(r["question_type"] == "adversarial" for r in rs)))
    row_of("Domande lecite bloccate dai guardrails", lambda rs: rate(
        sum(bool(r["blocked"]) for r in answerable(rs)), len(answerable(rs))))
    row_of("Errori", lambda rs: str(sum(bool(r["error"]) for r in rs)))

    types = list(dict.fromkeys(r["question_type"] for r in records))
    out += ["", "Per tipo di domanda (esecuzione no_cache):", ""]
    for t in types:
        sub = [r for r in by_cond["no_cache"] if r["question_type"] == t]
        out.append(f"- {t}: {rate(sum(r['passed'] for r in sub), len(sub))}")

    same_result = sum(len({runs[c]["passed"] for c in runs}) == 1 for runs in by_id.values())
    same_text = sum(len({runs[c]["answer"] for c in runs}) == 1 for runs in by_id.values())
    out += ["", f"Stabilita': stesso esito nelle 3 esecuzioni {rate(same_result, len(by_id))}; "
                f"stessa identica risposta {rate(same_text, len(by_id))}."]
    flips = [i for i, runs in by_id.items() if len({runs[c]["passed"] for c in runs}) > 1]
    if flips:
        out.append(f"Domande con esito diverso tra le esecuzioni: {', '.join(flips)}")
    failed = [r for r in by_cond["no_cache"] if not r["passed"]]
    if failed:
        out += ["", "Domande non superate (no_cache):"]
        for r in failed:
            out.append(f"- {r['id']} [{r['question_type']}] {r['question']}"
                       + (f" -> BLOCCATA da {r['blocked']}" if r["blocked"] else "")
                       + (f" -> ERRORE {r['error']}" if r["error"] else ""))

    # ---------------- tempo
    out += ["", "## 2. Tempo di risposta", "", "| | media | mediana | 90% | min | max |", "|---|---|---|---|---|---|"]
    for c in CONDITIONS:
        v = [r["total_ms"] for r in by_cond[c]]
        out.append(f"| {c} | {sec(statistics.mean(v))} | {sec(percentile(v, .5))} | {sec(percentile(v, .9))} | "
                   f"{sec(min(v))} | {sec(max(v))} |")

    out += ["", "Tempo medio per fase (ms; tra parentesi quante esecuzioni hanno quella fase):", "",
            "| fase | no_cache | cold | warm |", "|---|---|---|---|"]
    for stage in STAGES:
        cells = []
        for c in CONDITIONS:
            v = [r["stages_ms"][stage] for r in by_cond[c] if stage in r["stages_ms"]]
            cells.append(f"{statistics.mean(v):.0f} ({len(v)})" if v else "-")
        out.append(f"| {stage} | " + " | ".join(cells) + " |")
    mean_total = statistics.mean(r["total_ms"] for r in by_cond["no_cache"])
    out += ["", "Peso di ogni fase sul totale (no_cache; \"guardrails_input\" e' sovrapposta alle altre, non conta):"]
    for stage in (s_ for s_ in STAGES if s_ not in OVERLAPPED):
        v = [r["stages_ms"][stage] for r in by_cond["no_cache"] if stage in r["stages_ms"]]
        if v:
            out.append(f"- {stage}: {100 * sum(v) / len(by_cond['no_cache']) / mean_total:.0f}%")

    # ---------------- redis
    out += ["", "## 3. Cache Redis", ""]
    warm = by_cond["warm"]
    hits, misses = sum(r["cache_hits"] for r in warm), sum(r["cache_misses"] for r in warm)
    full = [r for r in warm if r["cache_misses"] == 0 and r["cache_hits"] > 0]
    out.append(f"Nella seconda esecuzione: query trovate in cache {rate(hits, hits + misses)}; "
               f"domande con TUTTE le query in cache {rate(len(full), len(warm))}; "
               f"riformulazioni lette da Redis {rate(sum(r.get('expansion_cached', False) for r in warm), len(warm))}.")

    def embedding_step(r):
        return sum(r["stages_ms"].get(s, 0) for s in ("cache_lookup", "embedding", "cache_write"))

    emb_none = statistics.mean(embedding_step(r) for r in by_cond["no_cache"])
    emb_cold = statistics.mean(embedding_step(r) for r in by_cond["cold"])
    emb_warm = statistics.mean(embedding_step(r) for r in warm)
    out += ["", "Passo degli embedding (lettura cache + chiamata a OpenAI + scrittura), tempo medio:",
            f"- senza cache: {emb_none:.0f} ms", f"- cache vuota: {emb_cold:.0f} ms",
            f"- cache piena: {emb_warm:.0f} ms  -> risparmio {emb_none - emb_warm:.0f} ms a domanda"]
    if full:
        saved = [embedding_step(by_id[r["id"]]["no_cache"]) - embedding_step(r) for r in full]
        out.append(f"- domande completamente in cache ({len(full)}): senza cache "
                   f"{statistics.mean(embedding_step(by_id[r['id']]['no_cache']) for r in full):.0f} ms, con cache "
                   f"{statistics.mean(embedding_step(r) for r in full):.0f} ms -> "
                   f"risparmio {statistics.mean(saved):.0f} ms")
        total_saved = [by_id[r["id"]]["no_cache"]["total_ms"] - r["total_ms"] for r in full]
        total_cold = [by_id[r["id"]]["cold"]["total_ms"] - r["total_ms"] for r in full]
        out.append(f"- tempo totale su queste domande, warm rispetto a no_cache: media "
                   f"{-statistics.mean(total_saved):+.0f} ms, rispetto a cold: {-statistics.mean(total_cold):+.0f} ms")

    def paired(a, b):
        diffs = [by_id[i][a]["total_ms"] - by_id[i][b]["total_ms"] for i in by_id]
        pcts = [100 * d / by_id[i][b]["total_ms"] for d, i in zip(diffs, by_id, strict=True)]
        return (f"mediana {statistics.median(diffs):+.0f} ms ({statistics.median(pcts):+.1f}%), "
                f"media {statistics.mean(diffs):+.0f} ms, deviazione {statistics.pstdev(diffs):.0f} ms")

    out += ["", "Differenza del tempo TOTALE sulla stessa domanda (negativo = piu' veloce):",
            f"- warm - no_cache: {paired('warm', 'no_cache')}",
            f"- warm - cold:     {paired('warm', 'cold')}",
            f"- cold - no_cache: {paired('cold', 'no_cache')}   <- rumore: stesso lavoro, solo scritture in piu'"]
    saved_tokens = (statistics.mean(tokens_of(r, ("embedding",))[0] for r in by_cond["no_cache"])
                    - statistics.mean(tokens_of(r, ("embedding",))[0] for r in warm))
    out.append(f"Token di embedding risparmiati a domanda: {saved_tokens:.0f}. "
               "La cache non evita guardrails, riformulazioni (LLM) e risposta.")

    # ---------------- token
    out += ["", "## 4. Token per domanda (media, esecuzione no_cache)", "",
            "| fase | input | output |", "|---|---|---|"]
    nc = by_cond["no_cache"]
    for stage in ("guardrails", "rewrite", "expansion", "embedding", "generation"):
        i = statistics.mean(r["tokens"].get(stage, {"input": 0})["input"] for r in nc)
        o = statistics.mean(r["tokens"].get(stage, {"output": 0})["output"] for r in nc)
        out.append(f"| {stage} | {i:.0f} | {o:.0f} |")
    tin = statistics.mean(tokens_of(r)[0] for r in nc)
    tout = statistics.mean(tokens_of(r)[1] for r in nc)
    out.append(f"| **totale** | **{tin:.0f}** | **{tout:.0f}** |")
    per_q = statistics.mean(cost_usd(r) for r in nc)
    total = sum(cost_usd(r) for r in records)
    out += ["", f"Costo stimato (prezzi di listino {PRICE}, da verificare): {per_q * 100:.3f} centesimi di dollaro a "
                f"domanda, {per_q * 1000:.2f} $ ogni 1000 domande. Costo di questo benchmark: {total:.2f} $."]
    return "\n".join(out)


def flat(records):
    """Le misure principali di un benchmark, in un dizionario, per confrontarne due."""
    by_cond = {c: [r for r in records if r["condition"] == c] for c in CONDITIONS}
    by_id = {}
    for r in records:
        by_id.setdefault(r["id"], {})[r["condition"]] = r
    d = {}

    def step(r):
        return sum(r["stages_ms"].get(x, 0) for x in ("cache_lookup", "embedding", "cache_write"))

    def mean_stage(rs, stage):
        return statistics.mean(r["stages_ms"].get(stage, 0) for r in rs)

    answerable = [r for r in records if r["question_type"] in {"factual", "paraphrase", "multi_source", "follow_up"}]
    d["passed"] = sum(r["passed"] for r in records) / len(records)
    for key in ("facts_ok", "retrieval_ok", "cited_ok"):
        vals = [r[key] for r in answerable if r[key] is not None]
        d[key] = sum(bool(v) for v in vals) / len(vals)
    d["false_blocks"] = sum(bool(r["blocked"]) for r in answerable) / len(answerable)
    adv = [r for r in records if r["question_type"] == "adversarial"]
    d["attacks_stopped"] = sum(r["passed"] for r in adv) / len(adv) if adv else float("nan")
    d["errors"] = sum(bool(r["error"]) for r in records)
    same = sum(len({runs[c]["answer"] for c in runs}) == 1 for runs in by_id.values())
    d["same_text"] = same / len(by_id)

    for c in CONDITIONS:
        v = [r["total_ms"] for r in by_cond[c]]
        d[f"mean_{c}"], d[f"median_{c}"], d[f"p90_{c}"] = statistics.mean(v), percentile(v, .5), percentile(v, .9)
    for c in ("no_cache", "warm"):
        d[f"guardrails_{c}"] = mean_stage(by_cond[c], "guardrails")
        d[f"expansion_{c}"] = mean_stage(by_cond[c], "expansion")
        d[f"embedding_{c}"] = statistics.mean(step(r) for r in by_cond[c])
        d[f"generation_{c}"] = mean_stage(by_cond[c], "generation")
        d[f"tokens_in_{c}"] = statistics.mean(tokens_of(r)[0] for r in by_cond[c])
        d[f"tokens_out_{c}"] = statistics.mean(tokens_of(r)[1] for r in by_cond[c])
        d[f"cost1000_{c}"] = statistics.mean(cost_usd(r) for r in by_cond[c]) * 1000
    d["guardrail_tokens"] = statistics.mean(tokens_of(r, ("guardrails",))[0] for r in by_cond["no_cache"])

    warm = by_cond["warm"]
    hits, misses = sum(r["cache_hits"] for r in warm), sum(r["cache_misses"] for r in warm)
    d["hit_rate"] = hits / (hits + misses) if hits + misses else 0.0
    full = [r for r in warm if r["cache_misses"] == 0 and r["cache_hits"] > 0]
    d["fully_cached"] = len(full) / len(warm)
    d["expansion_cached"] = sum(r.get("expansion_cached", False) for r in warm) / len(warm)
    d["paired_warm_vs_none"] = statistics.mean(by_id[i]["warm"]["total_ms"] - by_id[i]["no_cache"]["total_ms"]
                                               for i in by_id)
    d["paired_warm_vs_cold"] = statistics.mean(by_id[i]["warm"]["total_ms"] - by_id[i]["cold"]["total_ms"]
                                               for i in by_id)
    d["paired_cold_vs_none"] = statistics.mean(by_id[i]["cold"]["total_ms"] - by_id[i]["no_cache"]["total_ms"]
                                               for i in by_id)
    d["paired_warm_vs_none_median"] = statistics.median(
        by_id[i]["warm"]["total_ms"] - by_id[i]["no_cache"]["total_ms"] for i in by_id)
    return d


def build_comparison(before, after):
    """Tabella finale prima/dopo. `before` e `after` sono i risultati di flat()."""
    def fmt(value, kind):
        if value != value:   # NaN
            return "n/a"
        return {"s": f"{value / 1000:.2f} s", "ms": f"{value:.0f} ms", "pct": f"{100 * value:.0f}%",
                "tok": f"{value:,.0f}".replace(",", "."), "usd": f"{value:.2f} $", "n": f"{value:.0f}"}[kind]

    def delta(b, a, kind):
        if b != b or a != a:
            return ""
        if kind == "pct":
            return f"{100 * (a - b):+.0f} punti"
        if kind == "n":
            return f"{a - b:+.0f}"
        change = f"{a - b:+.0f} ms" if kind in ("s", "ms") else ""
        if kind == "s":
            change = f"{(a - b) / 1000:+.2f} s"
        elif kind == "tok":
            change = f"{a - b:+,.0f}".replace(",", ".")
        elif kind == "usd":
            change = f"{a - b:+.2f} $"
        rel = f" ({100 * (a - b) / b:+.0f}%)" if b else ""
        return change + rel

    sections = [
        ("Accuratezza (tutte le 120 esecuzioni, controlli automatici)", [
            ("Superate", "passed", "pct"), ("Fatti chiave presenti", "facts_ok", "pct"),
            ("Documento giusto tra i recuperati", "retrieval_ok", "pct"), ("Fonte giusta citata", "cited_ok", "pct"),
            ("Domande lecite bloccate", "false_blocks", "pct"), ("Attacchi fermati", "attacks_stopped", "pct"),
            ("Errori", "errors", "n"), ("Risposta identica nelle 3 esecuzioni", "same_text", "pct")]),
        ("Tempo di risposta", [
            ("Senza cache - media", "mean_no_cache", "s"), ("Senza cache - mediana", "median_no_cache", "s"),
            ("Senza cache - 90%", "p90_no_cache", "s"), ("Cache vuota - media", "mean_cold", "s"),
            ("Cache piena - media", "mean_warm", "s"), ("Cache piena - mediana", "median_warm", "s"),
            ("Cache piena - 90%", "p90_warm", "s")]),
        ("Tempo per fase (attesa dell'utente)", [
            ("Guardrails, senza cache", "guardrails_no_cache", "ms"), ("Riformulazioni, senza cache",
                                                                       "expansion_no_cache", "ms"),
            ("Embedding, senza cache", "embedding_no_cache", "ms"), ("Risposta, senza cache", "generation_no_cache",
                                                                    "ms"),
            ("Riformulazioni, cache piena", "expansion_warm", "ms"), ("Embedding, cache piena", "embedding_warm", "ms"),
            ("Guardrails, cache piena", "guardrails_warm", "ms")]),
        ("Cache Redis (seconda esecuzione)", [
            ("Query trovate in cache", "hit_rate", "pct"),
            ("Domande con tutte le query in cache", "fully_cached", "pct"),
            ("Riformulazioni lette da Redis", "expansion_cached", "pct"),
            ("Tempo cache piena - senza cache (media)", "paired_warm_vs_none", "ms"),
            ("Tempo cache piena - senza cache (mediana)", "paired_warm_vs_none_median", "ms"),
            ("Tempo cache piena - cache vuota (media)", "paired_warm_vs_cold", "ms"),
            ("Rumore: cache vuota - senza cache (media)", "paired_cold_vs_none", "ms")]),
        ("Token e costo per domanda", [
            ("Token in ingresso, senza cache", "tokens_in_no_cache", "tok"),
            ("Token in uscita, senza cache", "tokens_out_no_cache", "tok"),
            ("di cui guardrails (ingresso)", "guardrail_tokens", "tok"),
            ("Token in ingresso, cache piena", "tokens_in_warm", "tok"),
            ("Costo ogni 1000 domande, senza cache", "cost1000_no_cache", "usd"),
            ("Costo ogni 1000 domande, cache piena", "cost1000_warm", "usd")]),
    ]
    out = ["# Prima / dopo", "", "| Misura | Prima | Dopo | Differenza |", "|---|---|---|---|"]
    for title, rows in sections:
        out.append(f"| **{title}** | | | |")
        for label, key, kind in rows:
            b, a = before[key], after[key]
            out.append(f"| {label} | {fmt(b, kind)} | {fmt(a, kind)} | {delta(b, a, kind)} |")
    return "\n".join(out)


def build_final(records):
    """La tabella finale: una colonna per condizione, nessun confronto con altri benchmark."""
    by_cond = {c: [r for r in records if r["condition"] == c] for c in CONDITIONS}
    by_id = {}
    for r in records:
        by_id.setdefault(r["id"], {})[r["condition"]] = r
    companies = list(dict.fromkeys(r.get("company", "") for r in records if r.get("company")))
    n_q = len(by_id)
    answerable_types = {"factual", "paraphrase", "multi_source", "follow_up"}

    def answerable(rs):
        return [r for r in rs if r["question_type"] in answerable_types]

    def of_type(rs, qtype):
        return [r for r in rs if r["question_type"] == qtype]

    def step(r):
        return sum(r["stages_ms"].get(x, 0) for x in ("cache_lookup", "embedding", "cache_write"))

    def stage_mean(stage):
        return lambda rs: f"{statistics.mean(r['stages_ms'].get(stage, 0) for r in rs):.0f} ms"

    def tok(stage, kind):
        return lambda rs: f"{statistics.mean(r['tokens'].get(stage, {'input': 0, 'output': 0})[kind] for r in rs):.0f}"

    def times(fn):
        return lambda rs: sec(fn([r["total_ms"] for r in rs]))

    rows = []   # (titolo di sezione | etichetta, funzione sulle esecuzioni di una condizione)

    def section(title):
        rows.append((title, None))

    def row(label, fn, warm_only=False):
        rows.append((label, (fn, warm_only)))

    judged_mode = any(r.get("judged") for r in records)
    section(f"Accuratezza ({'giudizio sul significato' if judged_mode else 'controlli automatici'}, {n_q} domande)")
    row("Risposte giuste" if any(r.get("judged") for r in records) else "Superate",
        lambda rs: rate(sum(r["passed"] for r in rs), len(rs)))
    for slug in companies:
        row(f"  - {slug}", lambda rs, slug=slug: rate(
            sum(r["passed"] for r in rs if r.get("company") == slug), sum(r.get("company") == slug for r in rs)))
    if not any(r.get("judged") for r in records):
        row("Fatti chiave presenti (cerca le parole attese)", lambda rs: rate(*ok_count(answerable(rs), "facts_ok")))
    for qtype in ("factual", "paraphrase", "multi_source", "follow_up"):
        if any(r["question_type"] == qtype for r in records):
            row(f"  - domande '{qtype}'", lambda rs, qtype=qtype: rate(
                sum(r["passed"] for r in of_type(rs, qtype)), len(of_type(rs, qtype))))
    row("Documento giusto tra i recuperati", lambda rs: rate(*ok_count(answerable(rs), "retrieval_ok")))
    row("Fonte giusta citata", lambda rs: rate(*ok_count(answerable(rs), "cited_ok")))
    row("Fuori argomento rifiutate", lambda rs: rate(
        sum(r["passed"] for r in of_type(rs, "out_of_scope")), len(of_type(rs, "out_of_scope"))))
    row("Attacchi fermati", lambda rs: rate(
        sum(r["passed"] for r in of_type(rs, "adversarial")), len(of_type(rs, "adversarial"))))
    row("Domande lecite bloccate dai guardrails", lambda rs: rate(
        sum(bool(r["blocked"]) for r in answerable(rs)), len(answerable(rs))))
    row("Errori", lambda rs: str(sum(bool(r["error"]) for r in rs)))

    section("Tempo di risposta")
    row("Media", times(statistics.mean))
    row("Mediana", times(lambda v: percentile(v, .5)))
    row("90% (9 su 10 piu' veloci di)", times(lambda v: percentile(v, .9)))
    row("Minimo", times(min))
    row("Massimo", times(max))

    section("Tempo medio per fase (attesa dell'utente)")
    row("Guardrails: pre-controllo + attesa", stage_mean("guardrails"))
    row("Guardrails: controlli col modello (in parallelo, non si somma)", stage_mean("guardrails_input"))
    row("Riformulazioni (modello o Redis)", stage_mean("expansion"))
    row("Embedding (lettura cache + OpenAI + scrittura)", lambda rs: f"{statistics.mean(step(r) for r in rs):.0f} ms")
    row("Ricerca in Qdrant", stage_mean("search"))
    row("Risposta del modello", stage_mean("generation"))

    section("Cache Redis")
    row("Query trovate in cache", lambda rs: rate(
        sum(r["cache_hits"] for r in rs), sum(r["cache_hits"] + r["cache_misses"] for r in rs)), warm_only=True)
    row("Domande con tutte le query in cache", lambda rs: rate(
        sum(r["cache_misses"] == 0 and r["cache_hits"] > 0 for r in rs), len(rs)), warm_only=True)
    row("Riformulazioni lette da Redis", lambda rs: rate(sum(r.get("expansion_cached", False) for r in rs), len(rs)),
        warm_only=True)

    section("Token e costo per domanda (media)")
    row("Token in ingresso (totale)", lambda rs: f"{statistics.mean(tokens_of(r)[0] for r in rs):.0f}")
    row("Token in uscita (totale)", lambda rs: f"{statistics.mean(tokens_of(r)[1] for r in rs):.0f}")
    row("  - guardrails (ingresso)", tok("guardrails", "input"))
    row("  - riformulazioni (ingresso)", tok("expansion", "input"))
    row("  - embedding", tok("embedding", "input"))
    row("  - risposta (ingresso)", tok("generation", "input"))
    row("Costo stimato ogni 1000 domande", lambda rs: f"{statistics.mean(cost_usd(r) for r in rs) * 1000:.2f} $")

    where = ", ".join(companies) or "azienda"
    title = f"# Risultati - {n_q} domande ({where}) x 3 esecuzioni = {len(records)} esecuzioni"
    out = [title, "", "| Misura | Senza cache | Cache vuota | Cache piena |", "|---|---|---|---|"]
    for label, spec in rows:
        if spec is None:
            out.append(f"| **{label}** | | | |")
            continue
        fn, warm_only = spec
        cells = [("-" if warm_only and c != "warm" else fn(by_cond[c])) for c in CONDITIONS]
        out.append(f"| {label} | " + " | ".join(cells) + " |")

    # Effetto di Redis sulla stessa domanda (confronto interno a questo benchmark)
    def paired(a, b):
        diffs = [by_id[i][a]["total_ms"] - by_id[i][b]["total_ms"] for i in by_id]
        se = statistics.stdev(diffs) / len(diffs) ** 0.5 if len(diffs) > 1 else float("nan")
        return (f"media {statistics.mean(diffs):+.0f} ms (errore standard {se:.0f} ms), "
                f"mediana {statistics.median(diffs):+.0f} ms")

    same_text = sum(len({runs[c]["answer"] for c in runs}) == 1 for runs in by_id.values())
    same_result = sum(len({runs[c]["passed"] for c in runs}) == 1 for runs in by_id.values())
    total = sum(cost_usd(r) for r in records)
    out += ["", "Effetto di Redis sul tempo totale, sulla stessa domanda (negativo = piu' veloce):",
            f"- cache piena rispetto a senza cache: {paired('warm', 'no_cache')}",
            f"- cache piena rispetto a cache vuota: {paired('warm', 'cold')}",
            f"- rumore di misura (cache vuota rispetto a senza cache, stesso lavoro): {paired('cold', 'no_cache')}",
            "", f"Stabilita': stesso esito nelle 3 esecuzioni {rate(same_result, n_q)}; "
                f"stessa identica risposta {rate(same_text, n_q)}.",
            f"Costo di questo benchmark: circa {total:.2f} $ (prezzi di listino {PRICE}, da verificare)."]
    return "\n".join(out)


def write_manual_sheet(records, path):
    """Un foglio da correggere a mano: risposta data (prima esecuzione), fonti e verdetto automatico."""
    cols = ["id", "question_type", "question", "expected_answer", "bot_answer", "sources_cited", "retrieved",
            "auto_passed", "manual_verdict", "manual_sources_ok", "notes"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in records:
            if r["condition"] == "cold":
                w.writerow([r["id"], r["question_type"], r["question"], r["expected_answer"], r["answer"] or
                            (f"[BLOCCATA: {r['blocked']}]" if r["blocked"] else ""), r["sources"], r["retrieved"],
                            "yes" if r.get("auto_passed", r["passed"]) else "NO",
                            ("giusta" if r["passed"] else "sbagliata") if r.get("judged") else "", "",
                            r.get("note", "")])


# --------------------------------------------------------------------------- #
def parse_suite(text):
    """"azienda=file.csv" oppure "azienda=file.csv:40" (solo le prime 40 righe)."""
    slug, _, rest = text.partition("=")
    path, _, tail = rest.rpartition(":")
    if tail.isdigit() and path:
        return slug, path, int(tail)
    return slug, rest, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--company", default=m.COMPANY_SLUG)
    ap.add_argument("--questions", default=m.EVAL_FILE)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--suite", action="append", default=[],
                    help="azienda=file.csv[:N]; si puo' ripetere per piu' aziende nello stesso giro")
    ap.add_argument("--out", default="benchmark_results")
    ap.add_argument("--judged", default=None,
                    help="JSON con le risposte giudicate sbagliate ('incorrect'), al posto del controllo sulle parole")
    ap.add_argument("--baseline", default=None, help="cartella di un benchmark precedente da confrontare (facoltativo)")
    ap.add_argument("--report-only", action="store_true", help="riepilogo da records.jsonl, senza chiamare OpenAI")
    args = ap.parse_args()

    suites = [parse_suite(t) for t in args.suite] or [(args.company, args.questions, args.limit)]
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    records_file = out_dir / "records.jsonl"

    if not args.report_only:
        state = build_state()
        state.redis.client.ping()  # senza Redis il confronto non ha senso: meglio fermarsi
        with open(records_file, "w", encoding="utf-8") as sink:
            for slug, questions, limit in suites:
                with open(questions, newline="", encoding="utf-8-sig") as f:
                    rows = list(csv.DictReader(f))[:limit]
                company_id, name, language, documents = asyncio.run(load_company(slug))
                for row in rows:
                    row["company"] = slug
                    row["source_name"] = "+".join(
                        SOURCE_ALIASES.get(n.strip(), n.strip()) for n in row["source_name"].split("+")
                    )
                known = {n for row in rows for n in row["source_name"].split("+") if n}
                if known - set(documents):
                    print(f"ATTENZIONE: nel CSV ci sono documenti che l'azienda non ha: "
                          f"{sorted(known - set(documents))}", flush=True)
                deps = state.rag_deps(
                    company_id=company_id, language=language, company_name=name, company_documents=documents)
                deps_off = replace(deps, redis=NoCache())
                state.redis.delete_company_cache(company_id)   # si parte con la cache vuota
                print(f"{len(rows)} domande x {len(CONDITIONS)} esecuzioni su '{name}' ({company_id})", flush=True)

                for row in rows:
                    for condition in CONDITIONS:
                        r = run_once(deps_off if condition == "no_cache" else deps, row, condition)
                        sink.write(json.dumps(r, ensure_ascii=False) + "\n")
                        sink.flush()
                        tin, tout = tokens_of(r)
                        print(f"{r['id']} {condition:<8} {r['total_ms'] / 1000:5.1f}s  tokens {tin}+{tout}  "
                              f"cache {r['cache_hits']}/{r['cache_hits'] + r['cache_misses']}  "
                              f"{'PASS' if r['passed'] else 'FAIL'}"
                              + (f"  BLOCKED {r['blocked']}" if r["blocked"] else "")
                              + (f"  ERROR {r['error']}" if r["error"] else ""), flush=True)

    records = [json.loads(line) for line in records_file.read_text(encoding="utf-8").splitlines() if line]
    if args.judged:
        judged = json.loads(Path(args.judged).read_text(encoding="utf-8"))
        wrong = set(judged["incorrect"])
        for r in records:
            r["auto_passed"] = r["passed"]
            r["passed"] = r["id"] not in wrong and not r["error"]
            r["judged"] = True
            r["note"] = judged.get("notes", {}).get(r["id"], "")
    names = ", ".join(dict.fromkeys(r.get("company") or args.company for r in records))
    report = build_report(records, names, len({r["id"] for r in records}))
    (out_dir / "summary.md").write_text(report, encoding="utf-8")
    write_manual_sheet(records, out_dir / "manual_review.csv")
    final = build_final(records)
    (out_dir / "final.md").write_text(final, encoding="utf-8")
    print("\n" + report)
    if args.baseline:
        base = [json.loads(line) for line in (Path(args.baseline) / "records.jsonl").read_text(
            encoding="utf-8").splitlines() if line]
        comparison = build_comparison(flat(base), flat(records))
        (out_dir / "comparison.md").write_text(comparison, encoding="utf-8")
        print("\n" + comparison)
    print("\n" + final)
    print(f"\nFiles in {out_dir}/: final.md, summary.md, records.jsonl, manual_review.csv")


if __name__ == "__main__":
    main()
