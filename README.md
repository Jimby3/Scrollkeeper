# Scrollkeeper

A Discord bot that joins your DnD voice channel, records every player's audio, and saves an attributed transcript when the session ends.

```
[DungeonMaster 00:00:03]: Alright, we pick up where we left off
[Gandalf 00:00:08]: I roll to seduce the dragon
[DungeonMaster 00:00:11]: Roll with disadvantage
```

## Requirements

- Python 3.10+
- `ffmpeg` and `libopus0` installed (`sudo apt install -y ffmpeg libopus0`)

## Setup

```bash
# 1. Create virtualenv and install dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# openai-whisper may need this flag on some systems:
# pip install --no-build-isolation openai-whisper==20231117

# 2. Copy config and fill in your token + channel name
cp config.example.toml config.toml
```

Edit `config.toml`:

```toml
token = "YOUR_BOT_TOKEN"
target_channel = "Sessions"   # exact name of your DnD voice channel
whisper_model = "medium"      # tiny | base | small | medium | large
output_dir = "./transcripts"
```

## Running

```bash
source .venv/bin/activate
python bot.py
```

The bot will print `Logged in as Scrollkeeper` when ready. The first time it transcribes a session it will download the Whisper model (~1.5 GB for `medium`) — this only happens once.

## Usage

### Automatic

Join the voice channel named in `target_channel` — the bot joins automatically and starts recording. When the last person leaves, it stops, transcribes, and saves the transcript.

### Manual commands

| Command | What it does |
|---|---|
| `/record start` | Bot joins your current voice channel and starts recording |
| `/record stop` | Stops recording and saves the transcript |
| `/record status` | Shows how long the current session has been recording |

Transcripts are saved to `./transcripts/` as `YYYY-MM-DD_HH-MM-SS_session.txt`.

## Tips

- The bot posts a message in the text channel when recording starts and when the transcript is saved
- If the bot crashes mid-session, it saves whatever audio was buffered before exiting
- To get better transcription of fantasy names and DnD jargon, `large` model is more accurate but slower (~3x)
- Transcripts are plain text — easy to paste into ChatGPT for a session summary
