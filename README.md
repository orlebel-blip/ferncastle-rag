# Ferncastle Home support bot

[Open the indexer in Colab](https://colab.research.google.com/github/orlebel-blip/ferncastle-rag/blob/main/1-index-ferncastle-policy.ipynb) · [Open the chatbot in Colab](https://colab.research.google.com/github/orlebel-blip/ferncastle-rag/blob/main/2-ferncastle-chatbot.ipynb)

## Run the project

1. Use your own Supabase project. Load the supplied course file `ferncastle_seed.sql` once into a project with no existing Ferncastle data. Rerunning the seed drops the schema, including the index. Expect 15 customers, 30 products, 42 orders and 64 lines.
2. Grant each notebook access to `OPENAI_API_KEY` and `SUPABASE_DB_URI` in Colab Secrets. For the chatbot also set `LANGSMITH_API_KEY` or set `TRACE_ENABLED = False`. Keep the demo URL and traces private. The customer selector is a classroom login simulation.
3. Run notebook 1 through the search check. Run notebook 2 in a fresh session. Select **Homework tests** in Gradio. Each test starts a new conversation and uses the original question. Model calls and optional grading cost money. Save the full answers before ending the session.
4. For T12 expand Tool evidence and capture both the order rows and retrieved policy passages. Verify each required fact manually and record failures as well as passes in [tests.md](tests.md).

## Notebook 2 · ferncastle-agent-6.10

[Version 5.4 backup](https://github.com/orlebel-blip/ferncastle-rag/tree/ferncastle-agent-5.4)

The chatbot uses the Brightloop graph with one model bound to four tools. The model can call independent tools together, inspect their outputs, then write one customer answer with policy section citations. There is no separate planning model, text parser for business rules or final answer rewriter.

```mermaid
flowchart LR
    S([Start]) --> C[chatbot]
    C -->|tool calls| T[tools]
    T --> C
    C -->|answer| E([End])
```

Each user message allows up to five tool rounds, up to eight calls per round and at most five chat completions. Round one automatically searches the policy and reads the selected customer's orders in parallel, including for general questions. This avoids missed personal requests at the cost of additional order context. The model client can retry a transient failure once. Empty or failed initial retrieval stops the turn. Both calculators require section IDs from the current retrieval or shared context. Citations use (Section x.y) from current results or the shared policy context. A larger batch is declined before execution. In the last completion the model has no tools. Each new search query also uses an embedding. Exact query embeddings are cached for the session. The optional grader adds a separate call only when selected. The homework suite skips completed answers in the current session.

| Tool | Role |
|---|---|
| search_policy | Find up to six policy passages and their section IDs. The shared policy contains no customer records. |
| get_my_orders | Read only the active customer's orders, optionally by reference. |
| calendar_days | Use a recorded order, delivery or appointment date, add a signed calendar offset, and report elapsed and remaining days. |
| order_amount | Group eligible quantities by order, calculate percentage deductions or price differences, add eligible original credits and subtract a shared fee once. |

## Design decisions

- The PDF has numbered sections. We join pages before splitting so a page break cannot truncate a definition. A recursive splitter limits chunks to 1,000 characters with up to 150 characters of overlap within a section. This preserves citation boundaries and yields 27 chunks.
- Both notebooks use `text-embedding-3-small` with 1,536 dimensions. Supabase pgvector stores the index with HNSW and cosine search. LangChain retrieves up to six semantic matches per query. A single read-only lookup follows explicit section references in these matches within the same PDF. It adds at most eight distinct passages, without recursively expanding their links or embedding them again. Additional focused searches can retrieve exceptions or alternatives. No chapter is automatically added to every query.
- Sections 1.2 and 1.3 are extracted from the PDF and always supplied. They cost tokens each turn but avoid losing definitions or counting conventions on a narrow search.
- One `gpt-5.4-mini` agent (Responses API, medium reasoning effort) uses the two LangGraph nodes `chatbot` and `tools`. The application binds the customer to the tools and creates fresh memory on account changes. A user claiming another identity cannot override that parameter. Fixed parameterized SQL runs in read-only transactions. SQL exposes only whether a checkout note exists. This blocks instructions in free text but also hides legitimate note details.
- The model selects relevant sections and purchases. Only the separate grader sees expected facts.
- Python supplies weekdays for source events and computes calendar offsets relative to the recorded event and compares dates with February 15, 2027. Money uses Decimal with half-up cent rounding. Both calculators reload the scoped order. The calendar tool describes purchase, actual receipt and scheduled delivery separately. The prompt asks the agent to check exclusions before computing, preserve conditional options and distinguish policy silence from explicit denial. The agent must still select the correct event, terms, items, rates, credits and fees from evidence. Arithmetic tests cannot verify that judgment.
- Use Tool evidence or the private LangSmith trace to compare the retriever output, scoped order rows, calculator inputs and final answer. Each chat has its own thread. Only recent conversation text and current tool responses go to the model.

## Reflection

T12 was hardest because it combined an excluded rug, different fee rules for the table and lamps, and a single pickup fee. Python arithmetic made the $480.65 refund easier to verify against the order rows. In 6.8 the initial damage query missed the ordinary return window and fees, and the agent stopped without searching again. In 6.9 the model used order dates despite receiving the delivery rule and omitted warranty periods already in context. The 6.10 follow-up corrected both damage deadlines but still missed the conditional return. Before deployment I would authenticate customers, enforce access in the database and test cases where scheduled and actual deliveries differ.

## How the agent decides what to calculate

The calendar tool distinguishes opening dates, deadlines and event lookups. Only a missed deadline triggers one additional search for other remedies within the five-round limit. This can use one extra query embedding. It does not add another graph node or a separate reviewer. The agent must still identify other exclusions that are unrelated to dates.

For each requested item the model supplies eligibility, a reason tied to the order and a policy source before calculating. Whole-order mode requires every order line. The calculator keeps the decisions in the evidence, skips excluded lines and credits assembly only for included items. It cannot independently determine whether the model interpreted the cited rule correctly.

The same model invocation can request tools or produce a structured final answer. Orders are grouped by ID. The response contains a decision, relevant details and policy sources. The model explains policy terms including fixed charges. Python displays successful calculations from this turn without asking the model to reselect them. It groups dates by order, event, purpose and option (or source set if unlabeled), and amounts by order, line group, option and price-difference mode. The latest successful result in each group wins. Stable option labels matter: different labels can retain obsolete estimates and identical labels can merge distinct scenarios for the same items. Whole-order calculations show the original order total. No sentence filter rewrites the model's prose. A chapter may be cited when a subsection is available. This does not authorize unseen siblings or relax the source requirements for calculations. The format does not guarantee factual completeness.

## Offline checks

Install the LangGraph and langchain-openai dependencies from notebook 2 and run `python test_policy.py`. The tests load notebook definitions without secrets, service initialization or live tracing. They use mock model and database responses, a simulated retriever and the actual graph and calculators. Live testing remains separate.
