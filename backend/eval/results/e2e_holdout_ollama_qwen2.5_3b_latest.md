# End-to-end SQL accuracy: holdout set (14 questions)

SQL agent: ollama:qwen2.5:3b · scored 2026-12-14 08:55

| Schema context | Correct answers | SQL ran | Avg attempts | Avg SQL prompt tokens | Avg seconds |
|---|---|---|---|---|---|
| full | 7/14 (50%) | 13/14 | 1.21 | 2815 | 16 |
| graph_rag | 6/14 (43%) | 13/14 | 1.29 | 894 | 22 |

| Question | full | graph_rag |
|---|---|---|
| h01: Which suppliers have the longest lead times? | ❌ | ❌ |
| h02: Monthly number of invoices in 2025 | ✅ | ❌ |
| h03: Total quantity on hand by product category | ✅ | ✅ |
| h04: Average credit limit by customer segment | ✅ | ✅ |
| h05: Which customers in the West region spent the most last year? | ❌ | ❌ |
| h06: Share of shipments sent by Air from each warehouse | ❌ | ✅ |
| h07: Average discount given per invoice by payment method | ❌ | ❌ |
| h08: How many products does each supplier provide? | ✅ | ✅ |
| h09: Which states have the most customers? | 💥 | ❌ |
| h10: Total freight cost of shipments that contained Electronics products | ❌ | ❌ |
| h11: Average safety stock by warehouse region | ✅ | ✅ |
| h12: Count of paid versus unpaid invoices in 2026 | ✅ | ❌ |
| h13: Which products have never been sold? | ✅ | 💥 |
| h14: Monthly revenue from Wholesale customers | ❌ | ✅ |

✅ correct · ❌ ran but wrong answer · 💥 no working SQL
