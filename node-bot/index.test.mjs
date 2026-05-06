import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, readFileSync, writeFileSync, utimesSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { makeSessionId, writeWav, transcriptCommand, makeTranscriptFilename, makeSessionHeader, makeDailyFilename, appendToDaily, buildSummaryPrompt, findTranscriptFile, recapCommand } from './index.js';

test('makeSessionId returns ISO-like string with no colons', () => {
  const id = makeSessionId();
  assert.match(id, /^\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}/);
  assert.equal(id.includes(':'), false);
});

test('writeWav returns buffer with correct RIFF/WAVE header', () => {
  const pcm = Buffer.alloc(3840); // one 20ms Opus frame decoded (960 samples × 2ch × 2B)
  const wav = writeWav(pcm);
  assert.equal(wav.subarray(0, 4).toString(), 'RIFF');
  assert.equal(wav.subarray(8, 12).toString(), 'WAVE');
  assert.equal(wav.subarray(12, 16).toString(), 'fmt ');
  assert.equal(wav.readUInt16LE(20), 1);       // PCM format
  assert.equal(wav.readUInt16LE(22), 2);       // 2 channels
  assert.equal(wav.readUInt32LE(24), 48000);   // 48 kHz
  assert.equal(wav.subarray(36, 40).toString(), 'data');
  assert.equal(wav.readUInt32LE(40), pcm.length); // data chunk size
});

test('transcriptCommand has correct name and description', () => {
  const json = transcriptCommand.toJSON();
  assert.equal(json.name, 'transcript');
  assert.equal(json.description, 'Post the current session transcript to this channel');
});

test('transcriptCommand has no subcommands', () => {
  const json = transcriptCommand.toJSON();
  // A top-level command with no subcommands should have no options or empty options
  const subcommands = (json.options ?? []).filter((o) => o.type === 1 /* SUB_COMMAND */);
  assert.equal(subcommands.length, 0);
});

// --- makeTranscriptFilename ---

test('makeTranscriptFilename: both campaign and session_number', () => {
  assert.equal(
    makeTranscriptFilename('Stormhaven', 4, '2026-05-06'),
    'Stormhaven_S04_2026-05-06_session.txt',
  );
});

test('makeTranscriptFilename: only campaign', () => {
  assert.equal(
    makeTranscriptFilename('Stormhaven', null, '2026-05-06'),
    'Stormhaven_2026-05-06_session.txt',
  );
});

test('makeTranscriptFilename: only session_number', () => {
  assert.equal(
    makeTranscriptFilename(null, 4, '2026-05-06'),
    'S04_2026-05-06_session.txt',
  );
});

test('makeTranscriptFilename: neither — returns null', () => {
  assert.equal(makeTranscriptFilename(null, null, '2026-05-06'), null);
});

// --- makeSessionHeader ---

test('makeSessionHeader: both campaign and session_number', () => {
  assert.equal(
    makeSessionHeader('Stormhaven', 4, '2026-05-06'),
    '# Stormhaven — Session 4 — 2026-05-06\n',
  );
});

test('makeSessionHeader: only campaign', () => {
  assert.equal(
    makeSessionHeader('Stormhaven', null, '2026-05-06'),
    '# Stormhaven — 2026-05-06\n',
  );
});

test('makeSessionHeader: only session_number', () => {
  assert.equal(
    makeSessionHeader(null, 4, '2026-05-06'),
    '# Session 4 — 2026-05-06\n',
  );
});

test('makeSessionHeader: neither — returns null', () => {
  assert.equal(makeSessionHeader(null, null, '2026-05-06'), null);
});

// --- makeDailyFilename ---

test('makeDailyFilename: with campaign', () => {
  assert.equal(
    makeDailyFilename('Stormhaven', '2026-05-06'),
    'Stormhaven_2026-05-06_daily.txt',
  );
});

test('makeDailyFilename: no campaign', () => {
  assert.equal(
    makeDailyFilename(null, '2026-05-06'),
    '2026-05-06_daily.txt',
  );
});

// --- appendToDaily ---

test('appendToDaily: daily does not exist — creates it with transcript content', () => {
  const tmp = mkdtempSync(join(tmpdir(), 'scrollkeeper-test-'));
  try {
    const transcriptPath = join(tmp, 'session.txt');
    const dailyPath = join(tmp, 'daily.txt');
    writeFileSync(transcriptPath, 'Session one content\n', 'utf8');
    appendToDaily(transcriptPath, dailyPath);
    assert.equal(readFileSync(dailyPath, 'utf8'), 'Session one content\n');
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

test('appendToDaily: daily exists with content — appends with newline separator', () => {
  const tmp = mkdtempSync(join(tmpdir(), 'scrollkeeper-test-'));
  try {
    const transcriptPath = join(tmp, 'session.txt');
    const dailyPath = join(tmp, 'daily.txt');
    writeFileSync(dailyPath, 'Session one content\n', 'utf8');
    writeFileSync(transcriptPath, 'Session two content\n', 'utf8');
    appendToDaily(transcriptPath, dailyPath);
    assert.equal(readFileSync(dailyPath, 'utf8'), 'Session one content\n\nSession two content\n');
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

test('appendToDaily: transcript does not exist — daily is unchanged', () => {
  const tmp = mkdtempSync(join(tmpdir(), 'scrollkeeper-test-'));
  try {
    const transcriptPath = join(tmp, 'nonexistent.txt');
    const dailyPath = join(tmp, 'daily.txt');
    writeFileSync(dailyPath, 'Existing daily content\n', 'utf8');
    appendToDaily(transcriptPath, dailyPath);
    assert.equal(readFileSync(dailyPath, 'utf8'), 'Existing daily content\n');
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

// --- buildSummaryPrompt ---

test('buildSummaryPrompt: returns correct model', () => {
  const params = buildSummaryPrompt('Some transcript content');
  assert.equal(params.model, 'claude-sonnet-4-6');
});

test('buildSummaryPrompt: has max_tokens set', () => {
  const params = buildSummaryPrompt('Some transcript content');
  assert.ok(typeof params.max_tokens === 'number' && params.max_tokens > 0);
});

test('buildSummaryPrompt: system is array with one text block and cache_control', () => {
  const params = buildSummaryPrompt('Some transcript content');
  assert.ok(Array.isArray(params.system));
  assert.equal(params.system.length, 1);
  const block = params.system[0];
  assert.equal(block.type, 'text');
  assert.ok(typeof block.text === 'string' && block.text.length > 0);
  assert.deepEqual(block.cache_control, { type: 'ephemeral' });
});

test('buildSummaryPrompt: system prompt mentions D&D session headers', () => {
  const params = buildSummaryPrompt('Some transcript content');
  const systemText = params.system[0].text;
  assert.ok(systemText.includes('Key plot developments'));
  assert.ok(systemText.includes('Loot'));
  assert.ok(systemText.includes('Funny moments'));
});

test('buildSummaryPrompt: messages array contains transcript as user content', () => {
  const transcript = 'DM: You enter the tavern.\nPlayer: I look for trouble.';
  const params = buildSummaryPrompt(transcript);
  assert.ok(Array.isArray(params.messages));
  assert.equal(params.messages.length, 1);
  assert.equal(params.messages[0].role, 'user');
  assert.equal(params.messages[0].content, transcript);
});

// --- recapCommand ---

test('recapCommand has correct name and description', () => {
  const json = recapCommand.toJSON();
  assert.equal(json.name, 'recap');
  assert.ok(json.description.length > 0);
});

test('recapCommand has optional integer option named session', () => {
  const json = recapCommand.toJSON();
  const opt = (json.options ?? []).find((o) => o.name === 'session');
  assert.ok(opt, 'session option should exist');
  assert.equal(opt.type, 4 /* INTEGER */);
  assert.equal(opt.required, false);
});

// --- findTranscriptFile ---

test('findTranscriptFile: empty dir returns null', () => {
  const tmp = mkdtempSync(join(tmpdir(), 'scrollkeeper-recap-'));
  try {
    assert.equal(findTranscriptFile(tmp, null), null);
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

test('findTranscriptFile: nonexistent dir returns null', () => {
  assert.equal(findTranscriptFile('/tmp/no-such-dir-scrollkeeper-9999', null), null);
});

test('findTranscriptFile: no sessionNumber returns most recently modified _session.txt', () => {
  const tmp = mkdtempSync(join(tmpdir(), 'scrollkeeper-recap-'));
  try {
    const older = join(tmp, 'Stormhaven_S01_2026-01-01_session.txt');
    const newer = join(tmp, 'Stormhaven_S02_2026-05-06_session.txt');
    writeFileSync(older, 'session one');
    writeFileSync(newer, 'session two');
    // Force mtime so older is definitively older
    const oldTime = new Date('2026-01-01T00:00:00Z');
    const newTime = new Date('2026-05-06T00:00:00Z');
    utimesSync(older, oldTime, oldTime);
    utimesSync(newer, newTime, newTime);
    assert.equal(findTranscriptFile(tmp, null), newer);
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

test('findTranscriptFile: no sessionNumber ignores non-session .txt files', () => {
  const tmp = mkdtempSync(join(tmpdir(), 'scrollkeeper-recap-'));
  try {
    const daily = join(tmp, 'Stormhaven_2026-05-06_daily.txt');
    writeFileSync(daily, 'daily content');
    assert.equal(findTranscriptFile(tmp, null), null);
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

test('findTranscriptFile: sessionNumber matches by _S<nn>_ pattern', () => {
  const tmp = mkdtempSync(join(tmpdir(), 'scrollkeeper-recap-'));
  try {
    const s04 = join(tmp, 'Stormhaven_S04_2026-05-06_session.txt');
    const s05 = join(tmp, 'Stormhaven_S05_2026-05-07_session.txt');
    writeFileSync(s04, 'session four');
    writeFileSync(s05, 'session five');
    assert.equal(findTranscriptFile(tmp, 4), s04);
    assert.equal(findTranscriptFile(tmp, 5), s05);
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

test('findTranscriptFile: sessionNumber with no match returns null', () => {
  const tmp = mkdtempSync(join(tmpdir(), 'scrollkeeper-recap-'));
  try {
    writeFileSync(join(tmp, 'Stormhaven_S04_2026-05-06_session.txt'), 'session four');
    assert.equal(findTranscriptFile(tmp, 99), null);
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

test('findTranscriptFile: multiple matches for same session picks most recent', () => {
  const tmp = mkdtempSync(join(tmpdir(), 'scrollkeeper-recap-'));
  try {
    const fileA = join(tmp, 'Campaign_S04_2026-05-01_session.txt');
    const fileB = join(tmp, 'Campaign_S04_2026-05-06_session.txt');
    writeFileSync(fileA, 'earlier run');
    writeFileSync(fileB, 'later run');
    const oldTime = new Date('2026-05-01T00:00:00Z');
    const newTime = new Date('2026-05-06T00:00:00Z');
    utimesSync(fileA, oldTime, oldTime);
    utimesSync(fileB, newTime, newTime);
    assert.equal(findTranscriptFile(tmp, 4), fileB);
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});
