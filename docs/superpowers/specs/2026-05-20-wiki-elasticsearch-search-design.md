# Wiki Elasticsearch Search Design

**Goal:** Add Elasticsearch-backed search to the existing Wiki.js site without changing the wiki’s primary SQLite storage or exposing Elasticsearch publicly.

**Tech Stack:** Docker Compose, Wiki.js 2.x, Elasticsearch 7.17.x, SQLite (unchanged).

---

## Architecture

Run Elasticsearch as a single-node service in `docker-compose.yml` and configure the Wiki.js Search module to use it at `http://elasticsearch:9200` over the internal Docker network. Wiki content continues to live in SQLite, while search indexes are stored in Elasticsearch. Elasticsearch is not exposed on a host port.

---

## Components

1. **Elasticsearch service** (`elasticsearch`)
   - Image: `docker.elastic.co/elasticsearch/elasticsearch:7.17.x`
   - `discovery.type=single-node`
   - JVM heap capped (512MB–1GB) via `ES_JAVA_OPTS`
   - Persistent volume `es-data:/usr/share/elasticsearch/data`

2. **Wiki.js service** (`wikijs`)
   - SQLite configuration unchanged
   - Search module configured to point at `elasticsearch:9200`
   - Index name `wikijs` (or similar) in the module configuration

3. **Docs/config**
   - Short note in README/docs describing that Wiki.js search is backed by Elasticsearch and where to configure it in the admin UI.

---

## Data Flow

1. Wiki.js writes content to SQLite as usual.
2. The Search module sends indexing requests to Elasticsearch.
3. On initial enablement, a full reindex is triggered from the Wiki.js admin UI so existing pages become searchable.
4. Subsequent edits are indexed incrementally.

---

## Error Handling & Safety

- Elasticsearch is internal-only to avoid exposing an unauthenticated service.
- Use an ES healthcheck (or allow Wiki.js to retry) so search reconnects when ES is ready.
- If Elasticsearch is unavailable, the wiki still loads; only search fails until ES recovers.
- Heap limits prevent ES from starving other containers.

---

## Testing / Verification

- `docker compose up -d --build` and confirm Elasticsearch reports healthy.
- Configure the Wiki.js Search module to target `elasticsearch:9200`.
- Trigger a full reindex from the Wiki.js admin UI.
- Run a few searches in the Wiki.js UI to confirm results are returned.

---

## Scope Notes

- No migration off SQLite.
- No external exposure of Elasticsearch.
- No changes to bot or transcript services.
