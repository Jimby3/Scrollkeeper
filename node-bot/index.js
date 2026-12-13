import { appendFileSync, createWriteStream, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'fs';
import { dirname, join, resolve } from 'path';
import { spawn } from 'child_process';
import { createInterface } from 'readline';
import { fileURLToPath } from 'url';

import {
  Client,
  GatewayIntentBits,
  REST,
  Routes,
  SlashCommandBuilder,
} from 'discord.js';
import {
  EndBehaviorType,
  VoiceConnectionStatus,
  getVoiceConnection,
  joinVoiceChannel,
} from '@discordjs/voice';
// @discordjs/opus is a CJS native addon — use default import in ESM
import opusModule from '@discordjs/opus';
import TOML from '@iarna/toml';

const { OpusEncoder } = opusModule;

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);
const CONFIG_PATH = resolve(__dirname, '..', 'config.toml');

// --- Config ---
const cfg = TOML.parse(readFileSync(CONFIG_PATH, 'utf8'));
const TOKEN = cfg.token;
const TARGET_CHANNEL = cfg.target_channel ?? 'Sessions';
const WHISPER_MODEL = cfg.whisper_model ?? 'large-v3-turbo';
const OUTPUT_DIR = resolve(__dirname, '..', cfg.output_dir ?? './transcripts');
const RECORDINGS_DIR = resolve(__dirname, '..', cfg.recordings_dir ?? './recordings');
const DEBUG_AUDIO_DIR = cfg.debug_audio_dir
  ? resolve(__dirname, '..', cfg.debug_audio_dir)
  : null;
const PYTHON_CMD = cfg.python ?? 'python3';
const POST_TRANSCRIPT = cfg.post_transcript ?? false;
const SAVE_AUDIO = cfg.save_audio ?? false;
const CAMPAIGN = cfg.campaign ?? null;

// Auto-incrementing session number — bumps on each new calendar day, stable within a day.
// Computed fresh at each recording start (not at process start), since the bot
// process runs continuously across days (`restart: unless-stopped`).
const SESSION_STATE_PATH = resolve(OUTPUT_DIR, '.session_state.json');
function loadSessionState() {
  try { return JSON.parse(readFileSync(SESSION_STATE_PATH, 'utf8')); } catch { return null; }
}
function getSessionNumber() {
  const today = new Date().toLocaleDateString('en-CA');
  const state = loadSessionState();
  if (state && state.date === today) return state.number;
  const next = state ? state.number + 1 : (cfg.session_number ?? 1);
  writeFileSync(SESSION_STATE_PATH, JSON.stringify({ date: today, number: next }));
  return next;
}
const AI_SUMMARY = cfg.ai_summary ?? false;
const WIKI_SYNC = cfg.wiki?.enabled ?? false;
const TRANSCRIBE_INTERVAL_MS = (cfg.transcribe_interval_secs ?? 15) * 1000;

const SAMPLE_RATE = 48000;
const CHANNELS = 2;
const SAMPLE_WIDTH = 2;
const BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH;

// --- Exported pure functions and command builders (used by tests) ---

export function silenceBytesForGap(gapMs) {
  if (gapMs <= 20) return 0;
  return Math.round(gapMs / 1000 * BYTES_PER_SECOND);
}

export function makeSessionId() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}T${pad(d.getHours())}-${pad(d.getMinutes())}-${pad(d.getSeconds())}`;
}

export function writeWav(pcmBuffer) {
  const dataLen = pcmBuffer.length;
  const header = Buffer.alloc(44);
  header.write('RIFF', 0);
  header.writeUInt32LE(36 + dataLen, 4);
  header.write('WAVE', 8);
  header.write('fmt ', 12);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20);                       // PCM
  header.writeUInt16LE(CHANNELS, 22);
  header.writeUInt32LE(SAMPLE_RATE, 24);
  header.writeUInt32LE(BYTES_PER_SECOND, 28);
  header.writeUInt16LE(CHANNELS * SAMPLE_WIDTH, 32);
  header.writeUInt16LE(SAMPLE_WIDTH * 8, 34);
  header.write('data', 36);
  header.writeUInt32LE(dataLen, 40);
  return Buffer.concat([header, pcmBuffer]);
}

export function makeTranscriptFilename(campaign, sessionNumber, dateStr) {
  const parts = [];
  if (campaign) parts.push(campaign);
  if (sessionNumber != null) parts.push(`S${String(sessionNumber).padStart(2, '0')}`);
  if (parts.length === 0) {
    // Neither set — fall back to session-id style (caller passes the id as dateStr context)
    return null;
  }
  parts.push(dateStr);
  return parts.join('_') + '_session.txt';
}

export function makeSessionHeader(campaign, sessionNumber, dateStr) {
  if (!campaign && sessionNumber == null) return null;
  const parts = [];
  if (campaign) parts.push(campaign);
  if (sessionNumber != null) parts.push(`Session ${sessionNumber}`);
  parts.push(dateStr);
  return '# ' + parts.join(' — ') + '\n';
}

export function makeDailyFilename(campaign, sessionNumber, dateStr) {
  const parts = [];
  if (sessionNumber != null) parts.push(`S${String(sessionNumber).padStart(2, '0')}`);
  if (campaign) parts.push(campaign);
  parts.push(dateStr);
  return parts.join('_') + '.txt';
}

export function appendToDaily(transcriptPath, dailyPath) {
  if (!existsSync(transcriptPath)) return;
  const content = readFileSync(transcriptPath, 'utf8');
  const dailyExists = existsSync(dailyPath);
  const dailyHasContent = dailyExists && readFileSync(dailyPath, 'utf8').length > 0;
  if (dailyHasContent) {
    appendFileSync(dailyPath, '\n' + content, 'utf8');
  } else {
    writeFileSync(dailyPath, content, 'utf8');
  }
}

const SUMMARY_SYSTEM_PROMPT =
  'You are summarizing a D&D tabletop RPG session transcript. The transcript contains timestamped dialogue from players and a Dungeon Master.\n\n' +
  'Produce a concise bullet-point summary under these headers:\n' +
  '• Key plot developments\n' +
  '• Decisions made\n' +
  '• Notable combat / skill checks\n' +
  '• Loot & rewards\n' +
  '• Funny moments\n\n' +
  'Be specific and use character/place names from the transcript. Skip headers that have nothing to report. Keep the total summary under 400 words.';

export function buildSummaryInput(transcriptContent) {
  return transcriptContent;
}

async function generateSummary(transcriptContent) {
  if (!AI_SUMMARY || !transcriptContent?.trim()) return null;
  return new Promise((resolve) => {
    const proc = spawn('claude', ['-p', SUMMARY_SYSTEM_PROMPT], {
      stdio: ['pipe', 'pipe', 'inherit'],
    });
    let output = '';
    proc.stdout.on('data', (chunk) => { output += chunk; });
    proc.stdin.end(transcriptContent);
    proc.on('close', (code) => {
      if (code !== 0) {
        console.error('[summary] claude exited with code', code);
        resolve(null);
      } else {
        resolve(output.trim() || null);
      }
    });
    proc.on('error', (err) => {
      console.error('[summary] spawn error:', err.message);
      resolve(null);
    });
  });
}

async function syncWiki(transcriptPath) {
  if (!WIKI_SYNC || !transcriptPath) return;
  const scriptPath = resolve(__dirname, '..', 'wiki_sync.py');
  return new Promise((resolve) => {
    const proc = spawn(PYTHON_CMD, [scriptPath, transcriptPath], {
      stdio: ['ignore', 'inherit', 'inherit'],
    });
    proc.on('close', (code) => {
      if (code !== 0) console.error('[wiki] wiki_sync.py exited with code', code);
      resolve();
    });
    proc.on('error', (err) => {
      console.error('[wiki] spawn error:', err.message);
      resolve();
    });
  });
}

// --- Bot state ---
// session: null | { id, dir, startMs, users: Map, timer, manifest, transcribeRunning, worker, workerSend }
let session = null;

// --- Discord client ---
const client = new Client({
  intents: [GatewayIntentBits.Guilds, GatewayIntentBits.GuildVoiceStates],
});

// --- Session lifecycle ---

async function startSession(channel) {
  const id = makeSessionId();
  const dir = join(RECORDINGS_DIR, id);
  mkdirSync(dir, { recursive: true });
  mkdirSync(OUTPUT_DIR, { recursive: true });

  const sessionNumber = getSessionNumber();
  const now = new Date();
  const dateStr = now.toLocaleDateString('en-CA');
  const sessionFilename = makeTranscriptFilename(CAMPAIGN, sessionNumber, dateStr) ?? `${id}_session.txt`;
  const transcriptPath = join(OUTPUT_DIR, sessionFilename);

  const hh = String(now.getHours()).padStart(2, '0');
  const mm = String(now.getMinutes()).padStart(2, '0');
  appendFileSync(transcriptPath, `--- Session ${hh}:${mm} ---\n`, 'utf8');

  const campaignHeader = makeSessionHeader(CAMPAIGN, sessionNumber, dateStr);
  if (campaignHeader !== null) {
    appendFileSync(transcriptPath, campaignHeader, 'utf8');
  }

  const manifest = {
    session_id: id,
    session_number: sessionNumber,
    transcript_path: transcriptPath,
    whisper_model: WHISPER_MODEL,
    start_ms: now.getTime(),
    users: [],
  };
  writeFileSync(join(dir, 'manifest.json'), JSON.stringify(manifest, null, 2));

  session = {
    id,
    sessionNumber,
    dir,
    startMs: Date.now(),
    users: new Map(),
    timer: null,
    manifest,
    transcribeRunning: false,
    worker: null,
    workerSend: null,
  };

  attachAudioReceiver(channel);

  // Spawn persistent transcription worker — model loads once for the session.
  const scriptPath = resolve(__dirname, '..', 'transcribe.py');
  const workerProc = spawn(PYTHON_CMD, [scriptPath, '--worker', '--model', WHISPER_MODEL], {
    stdio: ['pipe', 'pipe', 'inherit'],
  });
  session.worker = workerProc;

  const pending = [];
  const rl = createInterface({ input: workerProc.stdout, crlfDelay: Infinity });

  let readyResolve;
  const readyPromise = new Promise((res) => { readyResolve = res; });

  rl.on('line', (line) => {
    try {
      const msg = JSON.parse(line);
      if (msg.ready) { readyResolve(); return; }
      const resolve = pending.shift();
      if (resolve) resolve(msg);
    } catch (_) {}
  });

  workerProc.on('exit', (code) => {
    if (session?.worker === workerProc) {
      if (code !== 0) console.error('[worker] exited unexpectedly with code', code);
      session.worker = null;
      session.workerSend = null;
    }
  });

  session.workerSend = (msg) => new Promise((resolve) => {
    pending.push(resolve);
    workerProc.stdin.write(JSON.stringify(msg) + '\n');
  });

  await readyPromise;
  console.log(`[session] started — ${id}`);
  session.timer = setInterval(() => runTranscribe(false), TRANSCRIBE_INTERVAL_MS);
}

async function stopSession() {
  if (!session) return null;
  clearInterval(session.timer);
  session.timer = null;

  for (const [, user] of session.users) {
    if (user.pcmStream) {
      await new Promise((done) => user.pcmStream.end(done));
    }
  }

  const sessionDir = session.dir;
  const transcriptPath = session.manifest.transcript_path;
  const sessionNumber = session.sessionNumber;

  // Wait for any in-progress live batch to finish before sending final, so
  // state.json isn't mid-write when the final batch reads it.
  while (session?.transcribeRunning) {
    await new Promise((r) => setTimeout(r, 200));
  }

  if (session.workerSend) {
    try {
      await session.workerSend({ session_dir: sessionDir, final: true });
    } catch (err) {
      console.error('[worker] final transcribe failed:', err?.message);
    }
    if (session?.worker) {
      const exitPromise = new Promise((done) => session.worker.once('close', done));
      session.worker.stdin.end();
      await exitPromise;
    }
  }

  console.log(`[session] stopped — transcript in ${transcriptPath}`);
  session = null;

  rmSync(sessionDir, { recursive: true, force: true });
  console.log(`[session] cleaned up ${sessionDir}`);
  return { transcriptPath, sessionNumber };
}

async function postTranscript(interaction, transcriptPath) {
  if (!existsSync(transcriptPath)) return;
  const content = readFileSync(transcriptPath, 'utf8');
  const lines = content.split('\n').filter(Boolean);
  let chunk = '';
  for (const line of lines) {
    if (chunk.length + line.length + 1 > 1900) {
      await interaction.followUp({ content: '```\n' + chunk + '\n```' });
      chunk = line;
    } else {
      chunk = chunk ? chunk + '\n' + line : line;
    }
  }
  if (chunk) await interaction.followUp({ content: '```\n' + chunk + '\n```' });
}

function ensureUserInManifest(userId, username) {
  if (session.users.has(userId)) return;
  const sessionOffset = (Date.now() - session.startMs) / 1000;
  const pcmPath = join(session.dir, `${userId}.pcm`);
  const pcmStream = createWriteStream(pcmPath, { flags: 'a' });
  session.users.set(userId, { username, sessionOffset, pcmStream, lastPcmEndMs: null });
  session.manifest.users.push({ user_id: userId, username, session_offset: sessionOffset });
  writeFileSync(
    join(session.dir, 'manifest.json'),
    JSON.stringify(session.manifest, null, 2),
  );
  console.log(`[session] new speaker: ${username} at +${sessionOffset.toFixed(1)}s`);
}

// --- Audio pipeline ---

function attachAudioReceiver(channel) {
  const connection = getVoiceConnection(channel.guild.id);
  if (!connection) return;
  const receiver = connection.receiver;
  const activeStreams = new Set(); // guard against double-subscribe per user

  receiver.speaking.on('start', async (userId) => {
    if (!session || activeStreams.has(userId)) return;
    activeStreams.add(userId);

    let username = `User${userId}`;
    try {
      const member = await channel.guild.members.fetch(userId);
      username = member.displayName;
    } catch (_) {}
    if (!session) return; // session may have ended during async fetch

    ensureUserInManifest(userId, username);
    const user = session.users.get(userId);
    if (!user) return;

    const opusStream = receiver.subscribe(userId, {
      end: { behavior: EndBehaviorType.AfterSilence, duration: 300 },
    });
    const encoder = new OpusEncoder(SAMPLE_RATE, CHANNELS);
    const debugChunks = (DEBUG_AUDIO_DIR && SAVE_AUDIO) ? [] : null;
    let isFirstPacket = true;

    opusStream.on('data', (pkt) => {
      try {
        const pcm = encoder.decode(pkt);
        if (isFirstPacket) {
          isFirstPacket = false;
          if (user.lastPcmEndMs !== null) {
            const silentBytes = silenceBytesForGap(Date.now() - user.lastPcmEndMs);
            if (silentBytes > 0) user.pcmStream.write(Buffer.alloc(silentBytes, 0));
          }
        }
        user.pcmStream.write(pcm);
        user.lastPcmEndMs = Date.now();
        if (debugChunks) debugChunks.push(pcm);
      } catch (_) {}
    });

    opusStream.on('close', () => {
      activeStreams.delete(userId);
      if (!debugChunks || debugChunks.length === 0) return;
      mkdirSync(DEBUG_AUDIO_DIR, { recursive: true });
      const wavPath = join(DEBUG_AUDIO_DIR, `${username}.wav`);
      writeFileSync(wavPath, writeWav(Buffer.concat(debugChunks)));
      console.log(`[debug] WAV saved → ${wavPath}`);
    });
  });
}

// --- Transcription via persistent worker ---

async function runTranscribe(isFinal) {
  if (!session?.workerSend) return;
  if (session.transcribeRunning && !isFinal) {
    console.log('[transcribe] skipping live run — previous still in progress');
    return;
  }
  session.transcribeRunning = true;
  try {
    const resp = await session.workerSend({ session_dir: session.dir, final: isFinal });
    console.log(`[transcribe] ${resp.status} — ${resp.segments ?? 0} new segment(s)`);
  } catch (err) {
    console.error('[transcribe] error:', err?.message);
  } finally {
    if (session) session.transcribeRunning = false;
  }
}

// --- Voice connection ---
// @discordjs/voice 0.19+ handles DAVE E2EE automatically via its bundled @snazzah/davey
// dependency — no manual key exchange or decryption wiring required.

async function joinChannel(channel) {
  const connection = joinVoiceChannel({
    channelId: channel.id,
    guildId: channel.guild.id,
    adapterCreator: channel.guild.voiceAdapterCreator,
    selfDeaf: false,
    selfMute: true,
  });

  connection.on(VoiceConnectionStatus.Disconnected, async () => {
    if (session) await stopSession();
  });

  return connection;
}

function leaveChannel(guildId) {
  const conn = getVoiceConnection(guildId);
  if (conn) conn.destroy();
}

// --- Slash commands ---

const recordCommand = new SlashCommandBuilder()
  .setName('record')
  .setDescription('Session recording controls')
  .addSubcommand((sub) =>
    sub.setName('start').setDescription('Start recording your current voice channel'),
  )
  .addSubcommand((sub) =>
    sub.setName('stop').setDescription('Stop recording and save transcript'),
  )
  .addSubcommand((sub) =>
    sub.setName('status').setDescription('Check if a session is being recorded'),
  );

export const transcriptCommand = new SlashCommandBuilder()
  .setName('transcript')
  .setDescription('Post the current session transcript to this channel');

export const recapCommand = new SlashCommandBuilder()
  .setName('recap')
  .setDescription('Post a "Previously on..." AI summary of a session transcript')
  .addIntegerOption((opt) =>
    opt.setName('session').setDescription('Session number to recap (omit for most recent)').setRequired(false),
  );

export function findTranscriptFile(outputDir, sessionNumber) {
  let files;
  try {
    files = readdirSync(outputDir);
  } catch {
    return null;
  }

  let candidates = files.filter((f) => f.endsWith('.txt'));

  if (sessionNumber != null) {
    const padded = String(sessionNumber).padStart(2, '0');
    candidates = candidates.filter((f) => {
      const m = f.match(/_S(\d+)_/);
      return m && parseInt(m[1], 10) === sessionNumber;
    });
    void padded; // sessionNumber comparison via parseInt is the canonical check
  } else {
    candidates = candidates.filter((f) => f.endsWith('_session.txt'));
  }

  if (candidates.length === 0) return null;

  let best = null;
  let bestMtime = -Infinity;
  for (const name of candidates) {
    const fullPath = join(outputDir, name);
    try {
      const { mtimeMs } = statSync(fullPath);
      if (mtimeMs > bestMtime) {
        bestMtime = mtimeMs;
        best = fullPath;
      }
    } catch {
      // skip unreadable files
    }
  }
  return best;
}

client.on('interactionCreate', async (interaction) => {
  if (!interaction.isChatInputCommand() || interaction.commandName !== 'record') return;
  const sub = interaction.options.getSubcommand();

  if (sub === 'start') {
    if (session) {
      return interaction.reply({ content: 'Already recording.', ephemeral: true });
    }
    const vc = interaction.member?.voice?.channel;
    if (!vc) {
      return interaction.reply({ content: 'You must be in a voice channel first.', ephemeral: true });
    }
    await interaction.deferReply();
    await joinChannel(vc);
    await startSession(vc);
    return interaction.editReply(`Recording started in **${vc.name}**.`);
  }

  if (sub === 'stop') {
    if (!session) {
      return interaction.reply({ content: 'Not currently recording.', ephemeral: true });
    }
    await interaction.deferReply();
    leaveChannel(interaction.guildId);
    const { transcriptPath, sessionNumber } = (await stopSession()) ?? {};
    if (transcriptPath) {
      const now = new Date();
      const dateStr = now.toLocaleDateString('en-CA');  // YYYY-MM-DD in local tz
      const dailyPath = join(OUTPUT_DIR, makeDailyFilename(CAMPAIGN, sessionNumber, dateStr));
      appendToDaily(transcriptPath, dailyPath);
    }
    syncWiki(transcriptPath);  // fire-and-forget — runs in background
    await interaction.editReply('Session complete. Transcript saved.');
    if (POST_TRANSCRIPT && transcriptPath) await postTranscript(interaction, transcriptPath);
    if (AI_SUMMARY && transcriptPath) {
      let transcriptContent = null;
      try {
        if (existsSync(transcriptPath)) {
          transcriptContent = readFileSync(transcriptPath, 'utf8');
        }
      } catch (_) {}
      if (transcriptContent && transcriptContent.trim()) {
        const summary = await generateSummary(transcriptContent);
        if (summary) {
          await interaction.followUp({ content: `**Session Summary**\n\n${summary}` });
        }
      }
    }
    return;
  }

  if (sub === 'status') {
    if (!session) {
      return interaction.reply({ content: 'Not recording.', ephemeral: true });
    }
    const elapsed = Math.floor((Date.now() - session.startMs) / 1000);
    const h = String(Math.floor(elapsed / 3600)).padStart(2, '0');
    const m = String(Math.floor((elapsed % 3600) / 60)).padStart(2, '0');
    const s = String(elapsed % 60).padStart(2, '0');
    return interaction.reply({
      content: `Recording active — ${h}:${m}:${s} elapsed.`,
      ephemeral: true,
    });
  }
});

client.on('interactionCreate', async (interaction) => {
  if (!interaction.isChatInputCommand() || interaction.commandName !== 'transcript') return;

  if (!session) {
    return interaction.reply({ content: 'Not currently recording.', ephemeral: true });
  }

  const transcriptPath = session.manifest.transcript_path;
  if (!existsSync(transcriptPath)) {
    return interaction.reply({
      content: 'No transcript yet — recording has just started.',
      ephemeral: true,
    });
  }

  // Read content before deferring so we can give an ephemeral reply if empty.
  let content;
  try {
    content = readFileSync(transcriptPath, 'utf8');
  } catch {
    return interaction.reply({ content: 'Could not read transcript.', ephemeral: true });
  }

  if (!content.trim()) {
    return interaction.reply({ content: 'The transcript is empty so far.', ephemeral: true });
  }

  try {
    await interaction.deferReply();
    await interaction.editReply("Here's what we have so far:");
    await postTranscript(interaction, transcriptPath);
  } catch {
    await interaction.followUp({ content: 'Could not read transcript.', ephemeral: true });
  }
});

client.on('interactionCreate', async (interaction) => {
  if (!interaction.isChatInputCommand() || interaction.commandName !== 'recap') return;

  if (!AI_SUMMARY) {
    return interaction.reply({
      content: 'AI summary is not configured. Set `ai_summary = true` in config.toml.',
      ephemeral: true,
    });
  }

  const sessionNumber = interaction.options.getInteger('session') ?? null;

  await interaction.deferReply();

  const transcriptPath = findTranscriptFile(OUTPUT_DIR, sessionNumber);

  if (!transcriptPath) {
    const msg = sessionNumber != null
      ? `No transcript found for session ${sessionNumber}.`
      : 'No transcripts found.';
    return interaction.followUp({ content: msg, ephemeral: true });
  }

  let content;
  try {
    content = readFileSync(transcriptPath, 'utf8');
  } catch {
    return interaction.followUp({ content: 'Could not read transcript file.', ephemeral: true });
  }

  const summary = await generateSummary(content);

  if (!summary) {
    return interaction.followUp({
      content: 'Could not generate summary. The API returned an error — try again later.',
      ephemeral: true,
    });
  }

  await interaction.followUp({ content: `**Previously on...**\n\n${summary}` });
});

// Recording is manual-only: use /record start and /record stop.

// --- Startup ---

client.once('ready', async () => {
  console.log(`[bot] logged in as ${client.user.tag}`);
  const rest = new REST().setToken(TOKEN);
  try {
    for (const [guildId] of client.guilds.cache) {
      await rest.put(Routes.applicationGuildCommands(client.user.id, guildId), {
        body: [recordCommand.toJSON(), transcriptCommand.toJSON(), recapCommand.toJSON()],
      });
    }
    console.log('[bot] /record, /transcript, and /recap slash commands registered');
  } catch (err) {
    console.error('[bot] command registration failed:', err.message);
  }
});

if (process.argv[1] === __filename) {
  client.login(TOKEN);
}
