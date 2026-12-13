# Scrollkeeper operations

Each player's audio is recorded on a separate track, so speaker attribution is exact. Word-level timestamps interleave dialogue across speakers — interjections appear in the right order rather than after the person who started talking finishes.

## Architecture

Docker services:

| Service | Port | Role |
|---|---|---|
| `bot` | — | Node.js Discord bot — records audio, runs Whisper transcription |
| `web` | 3000 | Python/FastAPI web UI — browse and search transcripts |
| `wikijs` | 3001 | Wiki.js 2.x — campaign wiki, auto-populated from transcripts |
| `elasticsearch` | — | Search index for Wiki.js |
| `wikijs-init` | — | One-shot busybox container that chowns the wiki DB volume |

The bot and web service run from the same Docker image (Python 3.11 + Node 20). Transcripts are written to `./transcripts/` and shared between `bot` and `web` via a bind mount.

## Setup

### 1. Configure

```bash
cp config.example.toml config.toml
# edit config.toml — set token and target_channel at minimum
```

### 2. Build and start

```bash
docker compose up -d --build
```

The bot starts watching your voice channel immediately. The web UI is at `http://localhost:3000`. Wiki.js is at `http://localhost:3001`.

If you want public HTTPS access, follow `cloudflare-tunnel-setup.md` to publish Scrollkeeper and Wiki.js through Cloudflare Tunnel. Set `scrollkeeper_url` to the public Scrollkeeper URL so wiki links point at the right host.

### Running without Docker

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd node-bot && npm install && cd ..

./start.sh
```

`start.sh` runs the Node bot and the Python web server side by side with prefixed log output.

**System deps:** `ffmpeg` and `libopus0` (`sudo apt install -y ffmpeg libopus0`)

## Configuration

```toml
token = "YOUR_BOT_TOKEN_HERE"
target_channel = "dnd-table"       # exact name of the voice channel to watch
whisper_model = "large-v3-turbo"   # large-v3-turbo | distil-large-v3 | medium | large-v3
output_dir = "./transcripts"
recordings_dir = "./recordings"

# Whisper device — "cpu" or "cuda" (GPU cuts transcription time ~5-10x)
device = "cpu"

# Campaign tagging — written into the transcript filename and header
# campaign = "Saltmarsh"
# session_number = 19

# Vocabulary hints — fantasy names and spell names Whisper tends to mangle.
# Most important terms should be near the end (Whisper reads ~200 tokens of context).
# whisper_prompt = "Juniper, Avionis, Lebron, Dredge, Monmerg, Saltmarsh. Eldritch Blast, Misty Step."

# Post transcript as a file to the text channel after /record stop
post_transcript = false

# Keep raw per-user WAV files for debugging
save_audio = false
debug_audio_dir = "./debug_audio"

# Post an AI summary to the text channel after each session (uses claude CLI)
ai_summary = false

# Campaign wiki — auto-populates NPC/location/item pages after each session.
# Requires Wiki.js running (included in docker-compose.yml).
# Get an API key from Wiki.js admin: Administration → API Access → New API Key
# [wiki]
# enabled = true
# url = "http://wikijs:3000"            # internal Docker URL
# api_key = "YOUR_WIKI_API_KEY"
# scrollkeeper_url = "http://localhost:3000"   # replace with the public Cloudflare URL when tunneling
```

Whisper models are downloaded on first use. `large-v3-turbo` is the best balance of speed and accuracy for D&D vocabulary (~800 MB). `large-v3` is highest quality (~3 GB, ~3× slower).

## Usage

Recording is manual. The bot does not join a channel by itself.

### Slash commands

| Command | What it does |
|---|---|
| `/record start` | Join your current voice channel and start recording |
| `/record stop` | Stop recording, transcribe, and save |
| `/record status` | Show how long the current session has been recording |

### Transcripts

Saved to `output_dir` as `YYYY-MM-DD.txt` (one file per calendar day, sessions separated by `--- Session HH:MM ---` headers). Browse them in the web UI at `http://localhost:3000`.

## Campaign Wiki

Wiki.js runs on port 3001. First-time setup:

1. `docker compose up -d wikijs`
2. Go to `http://localhost:3001` and complete the setup wizard (create admin account, keep SQLite)
3. Go to **Administration → API Access → New API Key**, name it `scrollkeeper`, grant Full Access, copy the key
4. Add to `config.toml`:
   ```toml
   [wiki]
   enabled = true
   url = "http://wikijs:3000"
   api_key = "YOUR_KEY_HERE"
   scrollkeeper_url = "http://localhost:3000"
   ```
5. `docker compose restart bot`

If you are using Cloudflare Tunnel, replace `scrollkeeper_url` with `https://scrollkeeper.yourdomain.com` and follow `cloudflare-tunnel-setup.md`.

After each session the bot spawns `wiki_sync.py`, which calls the Claude CLI to extract named entities from the transcript and upserts pages into Wiki.js — creating new pages on first mention and appending session-update blocks on subsequent ones. Manual edits by players are never overwritten.

When curating wiki pages from transcripts, keep the source material's tone when it matters. Funny, rude, or off-color lines from the sessions can stay in the wiki if they are part of the canon; do not silently sanitize them into something else.

Run manually against any transcript:

```bash
python wiki_sync.py transcripts/2026-05-21.txt
```

## Tips

- `save_audio = true` — keeps raw per-user WAV files in `debug_audio_dir`; replay them if transcription quality is off
- `whisper_prompt` — list your party members, major NPCs, and frequent spell names; makes a noticeable difference on fantasy vocabulary
- If the bot crashes mid-session it saves whatever was buffered before exiting
- Transcripts are plain text — easy to paste into any LLM for a session summary
