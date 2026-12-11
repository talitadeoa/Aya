"""Usage/cost aggregation for the dashboard."""

from __future__ import annotations


async def usage_summary(db, days: int = 30) -> dict:
    window = f"-{int(days)} day"
    totals = await db.fetchone(
        "SELECT COALESCE(SUM(cost_usd),0) AS cost, COALESCE(SUM(input_tokens),0) AS input_tokens,"
        " COALESCE(SUM(output_tokens),0) AS output_tokens,"
        " COALESCE(SUM(cache_read_tokens),0) AS cache_read,"
        " COALESCE(SUM(cache_write_tokens),0) AS cache_write,"
        " COUNT(*) AS calls FROM usage_events WHERE created_at >= datetime('now', ?)",
        (window,),
    )
    by_model = await db.fetchall(
        "SELECT provider, model, COUNT(*) AS calls, SUM(input_tokens) AS input_tokens,"
        " SUM(output_tokens) AS output_tokens, SUM(cost_usd) AS cost"
        " FROM usage_events WHERE created_at >= datetime('now', ?)"
        " GROUP BY provider, model ORDER BY cost DESC",
        (window,),
    )
    by_day = await db.fetchall(
        "SELECT substr(created_at, 1, 10) AS day, SUM(cost_usd) AS cost,"
        " SUM(input_tokens + output_tokens) AS tokens, COUNT(*) AS calls"
        " FROM usage_events WHERE created_at >= datetime('now', ?)"
        " GROUP BY day ORDER BY day",
        (window,),
    )
    by_kind = await db.fetchall(
        "SELECT kind, COUNT(*) AS calls, SUM(cost_usd) AS cost FROM usage_events"
        " WHERE created_at >= datetime('now', ?) GROUP BY kind ORDER BY cost DESC",
        (window,),
    )
    # Deterministic savings: automations and runs that used no model at all.
    automation_runs = await db.scalar(
        "SELECT COUNT(*) FROM automation_runs WHERE created_at >= datetime('now', ?)", (window,), 0
    )
    tool_calls = await db.scalar(
        "SELECT COUNT(*) FROM runs WHERE created_at >= datetime('now', ?) AND steps > 0", (window,), 0
    )
    return {
        "days": days,
        "totals": dict(totals) if totals else {},
        "by_model": [dict(r) for r in by_model],
        "by_day": [dict(r) for r in by_day],
        "by_kind": [dict(r) for r in by_kind],
        "deterministic": {"automation_runs": automation_runs, "agent_runs": tool_calls},
    }
