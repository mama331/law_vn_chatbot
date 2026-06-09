# LangGraph Workflow

This project uses LangGraph as a small, explicit orchestration layer around the existing VBPL RAG pipeline.

The current graph is intentionally simple so it is easy to learn and debug:

```text
START
  -> retrieve
  -> grade_context
      -> answer
      -> rewrite_query -> retrieve
      -> insufficient_context
  -> END
```

## Files

- `config/langgraph.yaml`: graph-level config.
- `src/be_chatbot_core/config/langgraph.py`: config loader.
- `src/be_chatbot_core/langgraph/workflow.py`: graph state, nodes, edges, and routing.
- `src/be_chatbot_core/cli/langgraph.py`: CLI entrypoint.

## State

The graph state is `LegalRAGState`, a `TypedDict` shared by all nodes:

```python
class LegalRAGState(TypedDict, total=False):
    question: str
    original_question: str
    active_query: str
    attempt_count: int
    rewrites: list[str]
    results: list[SearchResult]
    enough_context: bool
    answer: str
    sources: list[Source]
    trace: list[str]
```

Each node receives the current state and returns a partial update. LangGraph merges that update into the state before moving to the next node.

## Nodes

### `retrieve`

Input:

- `active_query`

Action:

- Calls `QdrantRetriever.search(...)`.
- Uses the same hybrid retrieval stack as `vbpl-search` and `vbpl-ask`.
- Returns retrieved `SearchResult` objects.

Output:

- `results`
- trace message like `retrieve attempt=1: 6 chunks`

### `grade_context`

Input:

- `results`

Action:

- Computes the best retrieval score.
- Checks whether the graph has enough context to answer.
- The thresholds come from `config/langgraph.yaml`:

```yaml
min_sources: 1
min_best_score: 0.2
```

Output:

- `enough_context`
- trace message like `grade_context: enough=True, best_score=0.9823`

### Conditional Route

After `grade_context`, the graph calls `_route_after_grading`.

If `enough_context` is true:

```text
grade_context -> answer
```

Otherwise:

```text
grade_context -> rewrite_query
```

If the graph has already reached `max_attempts`:

```text
grade_context -> insufficient_context
```

### `rewrite_query`

Input:

- `original_question`
- `active_query`
- `rewrites`
- `attempt_count`

Action:

- Calls the answer model with a short query-rewriting prompt.
- Produces a better legal search query.
- Increments `attempt_count`.

Output:

- `active_query`
- `attempt_count`
- `rewrites`

Then the graph loops back:

```text
rewrite_query -> retrieve
```

### `answer`

Input:

- `question`
- `results`

Action:

- Reuses `VBPLRAG._build_context(...)`.
- Reuses `VBPLRAG._build_prompt(...)`.
- Calls OpenAI Responses API with the model configured in `config/rag.yaml`.

Output:

- `answer`
- `sources`
- trace message like `answer: 6 sources`

### `insufficient_context`

Input:

- `question`
- `results`

Action:

- Returns a safe fallback answer without calling the LLM.

Output:

- `answer`: `Chưa tìm thấy căn cứ trực tiếp trong dữ liệu hiện có để trả lời câu hỏi này.`
- empty `sources`

## Run

Run with trace enabled:

```bash
uv run vbpl-ask-graph "Quyền và nghĩa vụ của công dân trong việc tiếp cận thông tin gồm những gì?" --trace --show-sources
```

Expected trace shape:

```text
[retrieve]
retrieved_chunks=6
  1. score=...

[grade_context]
enough_context=True

[answer]
Câu trả lời:
...
sources=[...]
```

Run without trace:

```bash
uv run vbpl-ask-graph "Quyền và nghĩa vụ của công dân trong việc tiếp cận thông tin gồm những gì?"
```

## Configuration

`config/langgraph.yaml` points to the existing RAG config:

```yaml
rag_config: "config/rag.yaml"
min_sources: 1
min_best_score: 0.2
max_attempts: 3
```

`config/rag.yaml` still controls:

- answer model
- temperature
- max output tokens
- max context tokens
- retrieval config path
- system prompt

`config/retrieval.yaml` still controls:

- Qdrant collection
- embedding model for query vectors
- top-k and candidate-k
- hybrid vector/keyword weights

## Why LangGraph Here?

The non-graph RAG flow is linear:

```text
retrieve -> answer
```

LangGraph makes the control flow explicit and gives us a natural place to add decision points:

- grade retrieved context before answering
- rewrite the query and retry retrieval up to 3 attempts
- route to a safe fallback when retrieval is weak
- add answer verification later
- add multi-step retrieval later

The current workflow is still intentionally small. It now includes one controlled loop for query rewriting and retrieval retry.

## Next Extensions

Good next steps for practicing LangGraph:

1. Add a `verify_answer` node after `answer`.
2. Add a route from `verify_answer` back to `rewrite_query` when citations are weak.
3. Add query-type routing for exact document-number lookup versus semantic search.
4. Add checkpointing when the graph has multi-turn conversation state.
