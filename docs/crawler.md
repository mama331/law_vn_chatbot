# External Crawler

The VBPL crawler is intentionally separated from the main RAG application.

## Purpose

The crawler is a data preparation step:

```text
vbpl.vn -> Markdown files -> chunking -> embeddings -> Qdrant -> RAG
```

The main application does not crawl live websites during search or answering. It only reads prepared Markdown chunks and Qdrant vectors.

## Package

Crawler code lives in:

```text
src/vbpl_external_crawler
```

Main RAG code lives in:

```text
src/be_chatbot_core
```

This keeps external data collection separate from retrieval, answering, API, and LangGraph orchestration.

## CLI

The existing command is preserved:

```bash
uv run --extra crawler vbpl-crawl --config config/vbpl.yaml
```

`pyproject.toml` points the command to:

```text
be_chatbot_core.cli.crawl:main
```

Crawler dependencies are optional. Install them only when crawling:

```bash
uv sync --extra crawler
```

Normal API, retrieval, embedding, and LangGraph usage only needs the core dependencies.

## Output Contract

The crawler writes Markdown files to `output_dir` from `config/vbpl.yaml`, usually:

```text
data/vbpl_md
```

Each Markdown file should start with:

```md
<!-- Source_URL: https://vbpl.vn/... -->
<!-- URL_MD5: ... -->
```

The RAG pipeline depends on this Markdown contract, not on the crawler implementation.

## When To Use

Run the crawler only when you need to refresh or expand the local legal corpus.

For normal chatbot usage, start from:

```bash
uv run vbpl-embed --config config/embedding.yaml
uv run vbpl-search "..."
uv run vbpl-ask "..."
uv run vbpl-ask-graph "..."
```
