import { test } from 'node:test';
import assert from 'node:assert/strict';
import { makeSessionId, writeWav, transcriptCommand, makeTranscriptFilename, makeSessionHeader } from './index.js';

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
