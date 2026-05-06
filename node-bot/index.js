import { createWriteStream, mkdirSync, readFileSync, writeFileSync } from 'fs';
import { dirname, join, resolve } from 'path';
import { spawn } from 'child_process';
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
const WHISPER_MODEL = cfg.whisper_model ?? 'large-v3';
const OUTPUT_DIR = resolve(__dirname, '..', cfg.output_dir ?? './transcripts');
const RECORDINGS_DIR = resolve(__dirname, '..', cfg.recordings_dir ?? './recordings');
const DEBUG_AUDIO_DIR = cfg.debug_audio_dir
  ? resolve(__dirname, '..', cfg.debug_audio_dir)
  : null;
const PYTHON_CMD = cfg.python ?? 'python3';
const TRANSCRIBE_INTERVAL_MS = 60_000;

const SAMPLE_RATE = 48000;
const CHANNELS = 2;
const SAMPLE_WIDTH = 2;
const BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH;

// --- Exported pure functions (used by tests) ---

export function makeSessionId() {
  return new Date().toISOString().slice(0, 19).replace(/:/g, '-');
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

// --- Bot state ---
// session: null | { id, dir, startMs, users: Map, timer, manifest, transcribeRunning }
let session = null;

// --- Discord client ---
const client = new Client({
  intents: [GatewayIntentBits.Guilds, GatewayIntentBits.GuildVoiceStates],
});

// --- Session lifecycle ---

function startSession(channel) {
  const id = makeSessionId();
  const dir = join(RECORDINGS_DIR, id);
  mkdirSync(dir, { recursive: true });
  mkdirSync(OUTPUT_DIR, { recursive: true });

  const transcriptPath = join(OUTPUT_DIR, `${id}_session.txt`);
  const manifest = {
    session_id: id,
    transcript_path: transcriptPath,
    whisper_model: WHISPER_MODEL,
    users: [],
  };
  writeFileSync(join(dir, 'manifest.json'), JSON.stringify(manifest, null, 2));

  session = {
    id,
    dir,
    startMs: Date.now(),
    users: new Map(),
    timer: null,
    manifest,
    transcribeRunning: false,
  };

  attachAudioReceiver(channel);
  session.timer = setInterval(() => runTranscribe(false), TRANSCRIBE_INTERVAL_MS);
  console.log(`[session] started — ${id}`);
}

async function stopSession() {
  if (!session) return;
  clearInterval(session.timer);
  session.timer = null;

  for (const [, user] of session.users) {
    if (user.pcmStream) {
      await new Promise((done) => user.pcmStream.end(done));
    }
  }

  await runTranscribe(true);
  console.log(`[session] stopped — transcript in ${session.manifest.transcript_path}`);
  session = null;
}

function ensureUserInManifest(userId, username) {
  if (session.users.has(userId)) return;
  const sessionOffset = (Date.now() - session.startMs) / 1000;
  const pcmPath = join(session.dir, `${userId}.pcm`);
  const pcmStream = createWriteStream(pcmPath, { flags: 'a' });
  session.users.set(userId, { username, sessionOffset, pcmStream });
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
    const debugChunks = DEBUG_AUDIO_DIR ? [] : null;

    opusStream.on('data', (pkt) => {
      try {
        const pcm = encoder.decode(pkt);
        user.pcmStream.write(pcm);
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

// --- Transcription subprocess ---

function runTranscribe(isFinal) {
  return new Promise((done) => {
    if (!session) return done();
    if (session.transcribeRunning && !isFinal) {
      console.log('[transcribe] skipping live run — previous still in progress');
      return done();
    }

    session.transcribeRunning = true;
    const scriptPath = resolve(__dirname, '..', 'transcribe.py');
    const args = [scriptPath, session.dir, '--model', WHISPER_MODEL];
    if (isFinal) args.push('--final');

    const proc = spawn(PYTHON_CMD, args, { stdio: 'inherit' });
    proc.on('close', () => {
      if (session) session.transcribeRunning = false;
      done();
    });
    proc.on('error', (err) => {
      console.error('[transcribe] subprocess error:', err.message);
      if (session) session.transcribeRunning = false;
      done();
    });
  });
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
    startSession(vc);
    return interaction.editReply(`Recording started in **${vc.name}**.`);
  }

  if (sub === 'stop') {
    if (!session) {
      return interaction.reply({ content: 'Not currently recording.', ephemeral: true });
    }
    await interaction.deferReply();
    leaveChannel(interaction.guildId);
    await stopSession();
    return interaction.editReply('Session complete. Transcript saved.');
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

// --- Auto-join / auto-leave ---

client.on('voiceStateUpdate', async (oldState, newState) => {
  if (newState.member?.user.bot || oldState.member?.user.bot) return;
  const guild = newState.guild ?? oldState.guild;
  const targetCh = guild.channels.cache.find(
    (ch) => ch.isVoiceBased?.() && ch.name === TARGET_CHANNEL,
  );
  if (!targetCh) return;

  if (newState.channelId === targetCh.id && !session && !getVoiceConnection(guild.id)) {
    await joinChannel(targetCh);
    startSession(targetCh);
  }

  if (oldState.channelId === targetCh.id) {
    const humans = targetCh.members.filter((m) => !m.user.bot);
    if (humans.size === 0 && session) {
      leaveChannel(guild.id);
      await stopSession();
    }
  }
});

// --- Startup ---

client.once('ready', async () => {
  console.log(`[bot] logged in as ${client.user.tag}`);
  const rest = new REST().setToken(TOKEN);
  try {
    for (const [guildId] of client.guilds.cache) {
      await rest.put(Routes.applicationGuildCommands(client.user.id, guildId), {
        body: [recordCommand.toJSON()],
      });
    }
    console.log('[bot] /record slash commands registered');
  } catch (err) {
    console.error('[bot] command registration failed:', err.message);
  }
});

if (process.argv[1] === __filename) {
  client.login(TOKEN);
}
