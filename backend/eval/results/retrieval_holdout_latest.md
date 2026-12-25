# Schema retrieval evaluation: holdout set (14 questions)

Store: neo4j · embeddings: ollama:nomic-embed-text · max_tables=4 threshold=0.35 columns_per_table=3

| Setup | All needed tables | Table recall | Table precision | Column recall (described) | Avg tokens | Token reduction |
|---|---|---|---|---|---|---|
| full schema | 100.0% | 1.0 | 0.205 | 1.0 | 2694 | - |
| graph_rag keyword | 92.9% | 0.976 | 0.657 | 0.936 | 510 | 81% |
| graph_rag keyword+vector | 100.0% | 1.0 | 0.72 | 1.0 | 591 | 78% |
