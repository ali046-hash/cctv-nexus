from typing import List, Optional


def _norm(k):
    return tuple(x.upper() for x in k) if isinstance(k, tuple) else k.upper()


def _group(items, key_fn):
    out = {}
    for key, subject, value in items:
        g = out.setdefault(_norm(key), {"key": key, "count": 0, "value": 0.0, "subjects": {}})
        g["count"] += 1
        g["value"] += value
        s = g["subjects"].setdefault(subject, {"subject": subject, "count": 0, "value": 0.0})
        s["count"] += 1
        s["value"] += value
    rows = []
    for g in out.values():
        rows.append({
            **key_fn(g["key"]),
            "count": g["count"],
            "value": round(g["value"], 2),
            "subjects": sorted(g["subjects"].values(), key=lambda s: (-s["count"], s["subject"])),
        })
    return sorted(rows, key=lambda r: (-r["count"], -r["value"]))


def compute_incident_stats(rows: List[dict], year: str, month: Optional[str]) -> dict:
    months = [f"{year}-{m:02d}" for m in range(1, 13)]
    writers = {}
    for r in rows:
        mk = (r.get("date") or "")[:7]
        if mk not in months:
            continue
        name = (r.get("team_member") or "").strip() or "—"
        writers.setdefault(name, [0] * 12)[months.index(mk)] += 1
    writer_rows = sorted(
        [{"name": n, "counts": c, "total": sum(c)} for n, c in writers.items()],
        key=lambda w: (-w["total"], w["name"]),
    )
    month_totals = [sum(w["counts"][i] for w in writer_rows) for i in range(12)]

    scope = [r for r in rows if (r.get("date") or "").startswith(month or year)]
    party_items, writer_items = [], []
    for r in scope:
        subject = (r.get("subject") or "").strip() or "—"
        value = float(r.get("value") or 0)
        writer_items.append(((r.get("team_member") or "").strip() or "—", subject, value))
        seen = set()
        for p in r.get("parties") or []:
            name = (p.get("name") or "").strip()
            if not name or (p.get("role") or "").strip().lower() == "guest":
                continue
            key = ((p.get("role") or "").strip(), name)
            if key in seen:
                continue
            seen.add(key)
            party_items.append((key, subject, value))

    return {
        "year": year,
        "month": month,
        "months": months,
        "writers": writer_rows,
        "month_totals": month_totals,
        "grand_total": sum(month_totals),
        "scope_count": len(scope),
        "scope_value": round(sum(float(r.get("value") or 0) for r in scope), 2),
        "parties": _group(party_items, lambda k: {"role": k[0], "name": k[1]}),
        "writer_subjects": _group(writer_items, lambda k: {"name": k}),
    }
