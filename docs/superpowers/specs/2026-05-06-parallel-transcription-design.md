# Parallel Per-User Transcription via Persistent Worker

**Date:** 2026-05-06
**Status:** Approved

## Problem

Transcription falls behind during live sessions because:
1. `transcribe.py` is spawned as a fresh subprocess every 15 seconds, reloading the Whisper model each time (5–10s for large models).
2. All users are processed sequentially inside that subprocess — with 5–6 players, each user queues behind the last.

This prevents using better models (e.g. `large-v3`) and causes a growing transcription backlog.

## Solution

Replace the per-interval subprocess with a single **persistent Python worker** that lives for the duration of the session. The worker loads the model once, then fans out per-user transcription jobs in parallel using a `ThreadPoolExecutor` and ctranslate2's `num_workers` parameter.

## Architecture

```
Session start
  └─ Node.js spawns transcribe.py --worker --model large-v3
       └─ Worker loads WhisperModel(num_workers=6) → writes {"ready": true} to stdout
       └─ Node.js starts interval timer

Every 15s:
  └─ Node.js writes {"session_dir": "...", "final": false}\n to worker stdin
       └─ Worker fans out one thread per user (ThreadPoolExecutor, max_workers=6)
            ├─ User A: read PCM → model.transcribe() → [(abs_time, username, word), ...]
            ├─ User B: read PCM → model.transcribe() → [...]
            └─ ...
       └─ All futures complete → merge all_words → words_to_utterances → append_segments
       └─ Worker writes {"status": "ok", "segments": N}\n to stdout
  └─ Node.js resolves promise, clears transcribeRunning flag

Session stop:
  └─ Node.js closes worker stdin → worker exits cleanly
```

## IPC Protocol

Newline-delimited JSON over stdin/stdout.

| Direction | Message | When |
|---|---|---|
| Node → Worker | `{"session_dir": "...", "final": false}` | Each interval |
| Node → Worker | `{"session_dir": "...", "final": true}` | On session stop |
| Worker → Node | `{"ready": true}` | Once, after model loads |
| Worker → Node | `{"status": "ok", "segments": N}` | After each run |
| Worker → Node | `{"status": "error", "message": "..."}` | On run failure |
| Node → Worker | *(close stdin)* | Signals shutdown |

## Components

### `transcribe.py` changes

- Extract per-user logic into `transcribe_user(user, session_dir, model, from_byte, final, session_offset, initial_prompt) -> list[tuple]` — returns `[(abs_time, username, word), ...]`
- Replace the sequential for-loop in `run()` with a `ThreadPoolExecutor(max_workers=6)` that submits one `transcribe_user` future per user
- Add `--worker` CLI flag that enters a stdin readline loop:
  - On each JSON line received: parse, call `run()`, write JSON response to stdout
  - On stdin EOF: exit cleanly
- Model init: `WhisperModel(model_name, device=device, compute_type="int8", num_workers=6)`
- State stays in memory between worker loop iterations; still flushed to `state.json` after each run

### `node-bot/index.js` changes

- `startSession`: after `attachAudioReceiver`, spawn worker with `spawn(PYTHON_CMD, [scriptPath, '--worker', '--model', WHISPER_MODEL], {stdio: ['pipe', 'pipe', 'inherit']})`. Set up readline on worker stdout. Resolve a `workerReady` promise when `{"ready": true}` is received. Start interval timer only after ready.
- `runTranscribe(isFinal)`: write one JSON line to `session.worker.stdin`; return a promise that resolves when the next stdout line arrives (the ack). Keep the existing `transcribeRunning` guard.
- `stopSession`: send `final: true` message, await ack, then call `worker.stdin.end()`, await worker exit.
- Error handling: `session.worker.on('exit', (code) => { if (code !== 0) log warning, clear worker ref })`.

## Concurrency Safety

- `num_workers=6` on the model allows up to 6 concurrent `model.transcribe()` calls without sharing concerns — ctranslate2 manages this internally.
- Each user has their own `.pcm` file — thread-isolated reads and trims, no cross-user file contention.
- `all_words` collection: each future returns its own list; lists are concatenated after `as_completed` loop, before merge. No shared mutable state during parallel phase.
- `words_to_utterances` and `append_segments` run single-threaded after all futures complete — unchanged from current behaviour.

## Why "skipping live run" Goes Away

The skip message fired because sequential processing of 5–6 users exceeded the 15s interval, leaving `transcribeRunning = true` when the next tick fired. With the persistent worker:

- No model reload per interval — that 5–10s overhead is eliminated
- All users run in parallel — 6 players take roughly the same wall-clock time as 1 player
- Each interval completes in seconds, not tens of seconds

The `transcribeRunning` guard is kept as a safety net for edge cases (very large audio chunks, slow hardware) but will not trigger under normal conditions.

Per-user independence is structural: each thread reads its own `.pcm` file, tracks its own byte offset, and returns its own word list. Threads share no mutable state. They only meet at the post-futures merge step (sorting by timestamp), which is read-only over their results.

## Error Handling

- If a user's transcription future raises, log a warning and skip that user for this interval (same behaviour as the current `except` block).
- If the worker process exits unexpectedly, Node.js detects via `proc.on('exit')`, logs a warning, and disables further transcription for the session.

## Testing

- `tests/test_transcribe.py`: update to test `transcribe_user()` directly and the new parallel `run()` output shape.
- `tests/test_bot.py` / `node-bot/index.test.mjs`: mock worker stdin/stdout instead of mocking `spawn` with a script path.
