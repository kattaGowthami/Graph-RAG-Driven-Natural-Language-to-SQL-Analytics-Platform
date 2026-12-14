# Schema retrieval evaluation: tuning set (34 questions)

Store: neo4j · embeddings: ollama:nomic-embed-text · max_tables=4 threshold=0.35 columns_per_table=3

| Setup | All needed tables | Table recall | Table precision | Column recall (described) | Avg tokens | Token reduction |
|---|---|---|---|---|---|---|
| full schema | 100.0% | 1.0 | 0.224 | 1.0 | 2670 | - |
| graph_rag keyword | 100.0% | 1.0 | 0.787 | 0.978 | 521 | 80% |
| graph_rag keyword+vector | 100.0% | 1.0 | 0.877 | 0.983 | 537 | 80% |

## Misses (graph_rag keyword+vector)

| Question | Missing tables | Missing described columns |
|---|---|---|
| q06: Gross margin by product category | - | invoices.status |
| q10: Which products are below their reorder point? | - | inventory.warehouse_id |
| q27: Total tax collected per quarter in 2025 | - | invoices.status |
