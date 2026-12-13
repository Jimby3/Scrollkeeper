import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, readFileSync, writeFileSync, utimesSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { makeSessionId, writeWav, transcriptCommand, makeTranscriptFilename, makeSessionHeader, makeDailyFilename, appendToDaily, buildSummaryInput, findTranscriptFile, recapCommand, silenceBytesForGap } from './index.js';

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

test('makeDailyFilename: session number + campaign', () => {
  assert.equal(
    makeDailyFilename('Stormhaven', 21, '2026-05-06'),
    'S21_Stormhaven_2026-05-06.txt',
  );
});

test('makeDailyFilename: session number, no campaign', () => {
  assert.equal(
    makeDailyFilename(null, 21, '2026-05-06'),
    'S21_2026-05-06.txt',
  );
});

test('makeDailyFilename: no session number, no campaign', () => {
  assert.equal(
    makeDailyFilename(null, null, '2026-05-06'),
    '2026-05-06.txt',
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

// --- buildSummaryInput ---

test('buildSummaryInput: returns the transcript content as-is', () => {
  const transcript = 'DM: You enter the tavern.\nPlayer: I look for trouble.';
  assert.equal(buildSummaryInput(transcript), transcript);
});

test('buildSummaryInput: content is unchanged (passthrough for stdin)', () => {
  const content = 'Some transcript content';
  assert.strictEqual(buildSummaryInput(content), content);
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

// --- silenceBytesForGap ---

test('silenceBytesForGap: gap <= 20ms returns 0', () => {
  assert.equal(silenceBytesForGap(0), 0);
  assert.equal(silenceBytesForGap(20), 0);
});

test('silenceBytesForGap: writes full gap with no cap', () => {
  const BYTES_PER_SECOND = 48000 * 2 * 2; // 192000
  // 5-minute gap — old code capped at 30s, new code writes the full amount
  assert.equal(silenceBytesForGap(300_000), Math.round(300 * BYTES_PER_SECOND));
});

test('silenceBytesForGap: 1 second gap produces correct byte count', () => {
  const BYTES_PER_SECOND = 48000 * 2 * 2;
  assert.equal(silenceBytesForGap(1000), BYTES_PER_SECOND);
});
