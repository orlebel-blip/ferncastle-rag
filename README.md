# Ferncastle Home support bot

[Open the indexer in Colab](https://colab.research.google.com/github/orlebel-blip/ferncastle-rag/blob/main/1-index-ferncastle-policy.ipynb) · [Open the chatbot in Colab](https://colab.research.google.com/github/orlebel-blip/ferncastle-rag/blob/main/2-ferncastle-chatbot.ipynb)

## Run the project

1. Use your own Supabase project. Load the supplied course file `ferncastle_seed.sql` once into a project with no existing Ferncastle data. Rerunning the seed drops the schema, including the index. Expect 15 customers, 30 products, 42 orders and 64 lines.
2. Grant each notebook access to `OPENAI_API_KEY` and `SUPABASE_DB_URI` in Colab Secrets. For the chatbot also set `LANGSMITH_API_KEY` or set `TRACE_ENABLED = False`. Keep the demo URL and traces private. The customer selector is a classroom login simulation.
3. Run notebook 1 through the search check. Run notebook 2 in a fresh session. Select **Homework tests** in Gradio. Each test starts a new conversation and uses the original question. Model calls and optional grading cost money. Save the full answers before ending the session.
4. For T12 expand Tool evidence and capture both the order rows and retrieved policy passages. Verify each required fact manually and record failures as well as passes in [tests.md](tests.md).

## Design decisions

- The PDF has numbered sections. We join pages before splitting so a page break cannot truncate a definition. A recursive splitter limits chunks to 1,000 characters with up to 150 characters of overlap within a section. This preserves citation boundaries and yields 27 chunks.
- Both notebooks use `text-embedding-3-small` with 1,536 dimensions. Supabase pgvector stores the index with HNSW and cosine search. LangChain retrieves up to six passages per query. The model can reformulate a query or fetch a full numbered section when a passage points elsewhere.
- Sections 1.2 and 1.3 are extracted from the PDF and always supplied. They cost tokens each turn but avoid losing definitions or counting conventions on a narrow search.
- One `gpt-4.1-mini` agent uses the two LangGraph nodes `chatbot` and `tools`. The application binds the customer to the tools and creates fresh memory on account changes. A user claiming another identity cannot override that parameter. Fixed parameterized SQL runs in read-only transactions. SQL exposes only whether a checkout note exists. This blocks instructions in free text but also hides legitimate note details.
- The model chooses which tools to call, which purchases matter and how to interpret policy. It may request more evidence before answering. Each turn allows ten rounds of tool calls. The agent never receives the test checklist.
- Python uses calendar dates relative to February 15, 2027. The money tool reloads prices for the current customer, checks quantities and rounds deductions half up to cents. It applies shared charges once per call. The model can still choose an incorrect line, rate or charge, so review its inputs and final answer.
- Diagnose mistakes by inspecting retrieved passages first, then the order rows, calculator arguments and final response. A missing section suggests a retrieval problem. Missing rows point to selection or query logic. If evidence is complete, check tool inputs and the final interpretation.

## Reflection on the first run

T12 was hardest because the answer combined line eligibility, different deductions and one shared fee. The bot returned $597 instead of $480.65, but the original answer alone cannot establish whether the fee rules were retrieved. In T8 the model listed both purchase dates yet applied the earlier deadline to both orders. T15 showed that a checkout note could influence the response despite the system prompt. Before deployment I would replace the demo selector with authenticated identity, enforce database permissions independently and repeat the evaluation on unfamiliar orders.

## Offline checks

Install the LangGraph and langchain-openai dependencies from notebook 2 and run `python test_policy.py`. The tests exercise the graph with scripted model responses, synthetic rows and a mock retriever. They also check tool schema binding, calculation inputs, session isolation and review separation. No live service is contacted. Run the homework suite separately to measure actual model performance.

## Evidence review in agent-v12

Each draft gets an extra model call to check its evidence before answering. This increases latency and cost and may trigger further tool calls. It runs independently of the optional homework grader. The amount tool adds original delivery and assembly charges only when marked refundable. New fees are separate. The model still needs to select the correct terms.

## agent-v13

The retriever also includes up to eight chunks from the highest-ranked passage's chapter. This can increase token costs. The calendar tool reads the selected event from the customer's order instead of accepting a model-generated date. Draft review flags missing sources, though the model still decides which tools to use.

## agent-v14

A chapter lookup includes its numbered subsections. Monetary calls wait for nonempty search results in the same turn. If a reviewed answer omits a recent order total, the agent has a chance to recalculate before responding. This may add calls. Checking that a number appears does not prove that the inputs or its interpretation are correct.
