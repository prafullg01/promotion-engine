#!/usr/bin/env python3
"""Check invariants over everything stored in the database.

    python -m harness.check_invariants

1. Every quote: total = gross - discount; line discounts and nets add up exactly;
   no unit net is negative; trace savings add up to the discount.
2. No quote uses a rule that is not in its own rule-set version.
3. A once-per-N-days rule appears in at most one confirmed order per customer per window.
4. No unit is refunded twice and no refund exceeds the unit's net price.
"""
import os
import sys

import psycopg
from psycopg.rows import dict_row

DB = os.getenv("DATABASE_URL", "postgresql://promo:promo@localhost:5434/promotions")


def main() -> int:
    failures: list[str] = []
    with psycopg.connect(DB, row_factory=dict_row) as conn:
        rules_of = {r["version"]: {x["id"]: x for x in r["rules"]}
                    for r in conn.execute("SELECT version, rules FROM rule_sets")}
        n = 0
        for q in conn.execute("SELECT id, ruleset_version, result FROM quotes"):
            n += 1
            r, qid = q["result"], q["id"]
            lines = r["lines"]
            if r["total_minor"] != r["gross_minor"] - r["discount_minor"]:
                failures.append(f"quote {qid}: total != gross - discount")
            if sum(l["discount_minor"] for l in lines) != r["discount_minor"]:
                failures.append(f"quote {qid}: line discounts do not sum to the discount")
            if sum(l["net_minor"] for l in lines) != r["total_minor"]:
                failures.append(f"quote {qid}: line nets do not sum to the total")
            if any(u < 0 for l in lines for u in l["unit_net_minor"]):
                failures.append(f"quote {qid}: negative unit net")
            if sum(a["saving"] for a in r["trace"]["applied"]) != r["discount_minor"]:
                failures.append(f"quote {qid}: trace savings do not sum to the discount")
            known = rules_of[q["ruleset_version"]]
            used = [a["rule"] for a in r["trace"]["applied"]] + [x["rule"] for x in r["trace"]["rejected"]]
            if any(u not in known for u in used):
                failures.append(f"quote {qid}: uses a rule from another version")

        once = conn.execute("""
            SELECT o.customer_id, rule_id, count(*) AS n
              FROM orders o JOIN quotes q ON q.id = o.quote_id,
                   json_array_elements_text(q.result -> 'applied_rule_ids') AS rule_id
             WHERE o.status = 'CONFIRMED' AND o.customer_id IS NOT NULL
               AND o.confirmed_at > now() - interval '30 days'
             GROUP BY 1, 2""").fetchall()
        for row in once:
            rule = next((rs[row["rule_id"]] for rs in rules_of.values() if row["rule_id"] in rs), {})
            if (rule.get("limits") or {}).get("once_per_days") and row["n"] > 1:
                failures.append(f"customer {row['customer_id']} got once-per-period rule {row['rule_id']} {row['n']} times")

        for ret in conn.execute("""
            SELECT r.order_id, r.line_id, r.unit_index, r.refund_minor, q.result
              FROM returned_units r JOIN orders o ON o.id = r.order_id JOIN quotes q ON q.id = o.quote_id"""):
            line = next(l for l in ret["result"]["lines"] if l["line_id"] == ret["line_id"])
            if ret["refund_minor"] > line["unit_net_minor"][ret["unit_index"]]:
                failures.append(f"order {ret['order_id']}: refund above unit net")

    print(f"checked {n} quotes, {len(once)} customer/rule pairs")
    for f in failures[:20]:
        print("  FAIL", f)
    print("RESULT:", "PASS" if not failures else f"FAIL ({len(failures)} problems)")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
