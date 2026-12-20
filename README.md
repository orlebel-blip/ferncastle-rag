# Ferncastle Home support bot

[Open the indexer in Colab](https://colab.research.google.com/github/orlebel-blip/ferncastle-rag/blob/main/1-index-ferncastle-policy.ipynb) · [Open the chatbot in Colab](https://colab.research.google.com/github/orlebel-blip/ferncastle-rag/blob/main/2-ferncastle-chatbot.ipynb)

## Run the project

1. Use your own Supabase project. Load the supplied course file `ferncastle_seed.sql` once into a project with no existing Ferncastle data. Rerunning the seed drops the schema, including the index. Expect 15 customers, 30 products, 42 orders and 64 lines.
2. Grant each notebook access to `OPENAI_API_KEY` and `SUPABASE_DB_URI` in Colab Secrets. For the chatbot also set `LANGSMITH_API_KEY` or set `TRACE_ENABLED = False`. Keep the demo URL and traces private. The customer selector is a classroom login simulation.
3. Run notebook 1 through the search check. Run notebook 2 in a fresh session. Select **Homework tests** in Gradio. Each test starts a new conversation and uses the original question. Model calls and optional grading cost money. Save the full answers before ending the session.
4. For T12 expand Tool evidence and capture both the order rows and retrieved policy passages. Verify each required fact manually and record failures as well as passes in [tests.md](tests.md).

## Design decisions

- The PDF has numbered sections. We join pages before splitting so a page break cannot truncate a definition. A recursive splitter limits chunks to 1,000 characters with up to 150 characters of overlap within a section. This preserves citation boundaries and yields 27 chunks.
- Both notebooks use `text-embedding-3-small` with 1,536 dimensions. Supabase pgvector stores the index with HNSW and cosine search. LangChain retrieves six candidates per query, interleaves related searches and deduplicates by section and offset. Each extra topic adds up to two passages to the final budget. This trades extra calls and context for better coverage of exceptions.
- Sections 1.2 and 1.3 are extracted from the PDF and always supplied. They cost tokens each turn but avoid losing definitions or counting conventions on a narrow search.
- One `gpt-4.1-mini` agent uses the two LangGraph nodes `chatbot` and `tools`. The application binds the customer to the tools and creates fresh memory on account changes. A user claiming another identity cannot override that parameter. Fixed parameterized SQL runs in read-only transactions. SQL classifies checkout notes into limited topics to keep embedded instructions away from the model. Emails and uploaded documents pose similar risks.
- Python uses calendar dates relative to February 15, 2027 and Decimal amounts with half-up rounding per line. The agent chooses the policy interpretation. The calculator uses the scoped prices and quantities and deducts the shared charge once. Incorrect eligibility or rate selection can still yield an incorrect total.
- Diagnose mistakes by inspecting retrieved passages first, then the order rows, calculator arguments and final response. A missing section suggests a retrieval problem. Missing rows point to selection or query logic. If evidence is complete, check tool inputs and the final interpretation.

## Reflection on the first run

T12 was hardest because the answer combined line eligibility, different deductions and one shared fee. The bot returned $597 instead of $480.65, but the original answer alone cannot establish whether the fee rules were retrieved. In T8 the model listed both purchase dates yet applied the earlier deadline to both orders. T15 showed that a checkout note could influence the response despite the system prompt. Before deployment I would replace the demo selector with authenticated identity, enforce database permissions independently and repeat the evaluation on unfamiliar orders.

## Offline checks

With Python 3.11+, Pydantic 2 and pypdf installed, run `python test_policy.py` from the repository root. It extracts the calculation functions from notebook 2 and reads the policy PDF. Synthetic orders exercise different dates, quantities, categories, purchase scopes and delivery methods. One test changes the rates in memory to verify the calculation follows the supplied policy. These checks start from structured selections and do not exercise retrieval, model decisions or LangSmith.
