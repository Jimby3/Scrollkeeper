![Scrollkeeper](docs/banner.svg)

Scrollkeeper gives a D&D group a searchable transcript and a campaign wiki from each Discord session.

![A wiki page for the NPC Arcturus, with his role, his estate, and what he told the party in each session.](docs/media/wiki.png)

## What it does

- Records each player on a separate track, so every line has the right speaker.
- Transcribes during the session with faster-whisper, on a CPU or a GPU.
- Merges the tracks by word time, so an interruption lands where it happened.
- Writes wiki pages for NPCs, locations, items, and factions after the session, and adds to them later.
- Serves the transcripts in a web page with search and word statistics for each speaker.

## Quick start

You need Docker with Compose and a [Discord bot token](https://discord.com/developers/applications).

```sh
git clone https://github.com/Jimby3/Scrollkeeper.git && cd Scrollkeeper
cp config.example.toml config.toml   # set token
docker compose up -d --build
```

Join a voice channel and run `/record start`. Run `/record stop` to get the transcript. It is at `http://localhost:3000`.

The wiki needs a one-time setup and the Claude CLI. The steps are in [docs/OPERATIONS.md](docs/OPERATIONS.md).

## Test

```sh
cp -n config.example.toml config.toml
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt httpx
.venv/bin/python -m pytest tests
(cd node-bot && npm install && npm test)
```

## Architecture

```mermaid
flowchart LR
  D[Discord voice] -->|one Opus stream per player| B[Node.js bot]
  B -->|PCM files| T[Whisper worker]
  T -->|merged text| F[(Transcripts)]
  F --> W[FastAPI web page]
  F --> S[wiki_sync.py] --> C[Claude CLI]
  S --> J[Wiki.js]
```

The bot writes raw audio for each player to disk. A Python worker transcribes each track and returns word times. `merger.py` joins the words into one timeline. `wiki_sync.py` asks Claude for the named entities, then creates or extends the Wiki.js pages over GraphQL.

## Status

In use by one D&D group.
