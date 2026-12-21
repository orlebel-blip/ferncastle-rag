# Ferncastle Home support bot

[Open the indexer in Colab](https://colab.research.google.com/github/orlebel-blip/ferncastle-rag/blob/main/1-index-ferncastle-policy.ipynb) · [Open the chatbot in Colab](https://colab.research.google.com/github/orlebel-blip/ferncastle-rag/blob/main/2-ferncastle-chatbot.ipynb)

## Run the project

1. Use your own Supabase project. Load the supplied course file `ferncastle_seed.sql` once into a project with no existing Ferncastle data. Rerunning the seed drops the schema, including the index. Expect 15 customers, 30 products, 42 orders and 64 lines.
2. Grant each notebook access to `OPENAI_API_KEY` and `SUPABASE_DB_URI` in Colab Secrets. For the chatbot also set `LANGSMITH_API_KEY` or set `TRACE_ENABLED = False`. Keep the demo URL and traces private. The customer selector is a classroom login simulation.
3. Run notebook 1 through the search check. Run notebook 2 in a fresh session. Select **Homework tests** in Gradio. Each test starts a new conversation and uses the original question. Model calls and optional grading cost money. Save the full answers before ending the session.
4. For T12 expand Tool evidence and capture both the order rows and retrieved policy passages. Verify each required fact manually and record failures as well as passes in [tests.md](tests.md).

## Notebook 2 · ferncastle-agent-5.4

The planner selects evidence. The resolver proposes a response and calculation inputs. For account questions the resolver gets one correction attempt only if local checks reject its proposed inputs. When calculations are needed the agent drafts its final response after the tools return. Only recent conversation and current evidence go to the model. Case IDs and grading criteria stay outside the customer agent.

**Cost controls.** General questions normally use two chat calls. Personal requests use two chat calls plus one for synthesis when calculations run. An unsupported proposal may require one correction call. Exact search embeddings are cached in memory for the runtime (64 entries). Account records are read fresh. Grading is off by default. A batch skips answered cases in the same session. Selecting a case to rerun it starts a paid request. Local checks can flag missing numbers or sources but do not give a semantic verdict.

| Tool | Role |
|---|---|
| search_policy | Run vector retrieval and optionally include selected chapters from the generated directory. |
| get_my_orders | Read the active customer's order lines. |
| calendar_days | Compute deadlines and elapsed days from actual order events. |
| order_amount | Use recorded prices and quantities to calculate deductions, credits and net amounts. |

## Design decisions

- The PDF has numbered sections. We join pages before splitting so a page break cannot truncate a definition. A recursive splitter limits chunks to 1,000 characters with up to 150 characters of overlap within a section. This preserves citation boundaries and yields 27 chunks.
- Both notebooks use `text-embedding-3-small` with 1,536 dimensions. Supabase pgvector stores the index with HNSW and cosine search. LangChain retrieves up to six passages per query. The retriever expands matching chapters, related headings and cross-references and includes the directory entry for customer care. This adds database reads and context.
- Sections 1.2 and 1.3 are extracted from the PDF and always supplied. They cost tokens each turn but avoid losing definitions or counting conventions on a narrow search.
- One `gpt-4.1-mini` agent uses the two LangGraph nodes `chatbot` and `tools`. The application binds the customer to the tools and creates fresh memory on account changes. A user claiming another identity cannot override that parameter. Fixed parameterized SQL runs in read-only transactions. SQL exposes only whether a checkout note exists. This blocks instructions in free text but also hides legitimate note details.
- The model selects relevant sections and purchases. Only the separate grader sees expected facts.
- Python uses calendar dates relative to February 15, 2027. The tools reload account data, check the date snapshot and round deductions half up to cents. The graph checks evidence references, rates, quantities, date offsets, linked cutoffs and duplicate charges. Each order receives at most one amount calculation. An elapsed eligibility cutoff removes the linked payout, while a rate change leaves the applicable paid option available. Customers see concise summaries. Full tool inputs and outputs remain in Tool evidence and LangSmith. Semantic applicability, mapping a product to a rule, and whether an option was missed still depend on the model. English wording and numeric calendar periods affect the evidence checks. Multiple simultaneous alternative payouts for one order require clarification.
- Diagnose mistakes by inspecting retrieved passages first, then the order rows, calculator arguments and final response. A missing section suggests a retrieval problem. Missing rows point to selection or query logic. If evidence is complete, check tool inputs and the final interpretation.

## Reflection on the first run

T12 was hardest because the answer combined line eligibility, different deductions and one shared fee. The bot returned $597 instead of $480.65, but the original answer alone cannot establish whether the fee rules were retrieved. In T8 the model listed both purchase dates yet applied the earlier deadline to both orders. T15 showed that a checkout note could influence the response despite the system prompt. Before deployment I would replace the demo selector with authenticated identity, enforce database permissions independently and repeat the evaluation on unfamiliar orders.

## Offline checks

Install the LangGraph and langchain-openai dependencies from notebook 2 and run `python test_policy.py`. The tests exercise the graph with scripted model responses, synthetic rows and a mock retriever. They also check tool schema binding, calculation inputs, session isolation and review separation. No live service is contacted. Run the homework suite separately to measure actual model performance.

The calculation plan marks each line eligible or excluded independently of its fee rate. The final response separates the decision, details, limitations and references. The app checks supplied section IDs against retrieved passages. Matching an ID cannot guarantee that the model interpreted the passage correctly.

The plan identifies any new fixed charge by reference to a dollar amount in the retrieved policy. Line deductions are calculated separately. The agent still has to choose the correct reference. The order query derives assembly booking from the fee as documented in the course schema.
