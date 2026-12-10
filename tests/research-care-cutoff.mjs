import assert from 'node:assert/strict';
import test from 'node:test';
import { openTestStore, testClock, patient, lab } from './support/helpers.mjs';

const first = '2150-03-01T08:00:00.000Z';
const cutoff = '2150-03-01T10:00:00.000Z';
const later = '2150-03-01T14:00:00.000Z';
const recorded = '2026-03-01T08:00:00.000Z';

test('T01 older note and diagnosis versions survive a care cutoff; history excludes the edits', async () => {
  const { store } = await openTestStore({ clock: testClock(recorded) });
  try {
    const p = await store.save('Patient', patient());
    const branch = await store.fork({ kind: 'sandbox', careCap: cutoff });
    const outcomes = [];
    for (const [type, details] of [
      ['Condition', { clinicalStatus: { coding: [{ code: 'active' }] }, code: { text: 'Synthetic finding' } }],
      ['DocumentReference', { status: 'current', content: [{ attachment: { contentType: 'text/plain', data: 'U3ludGhldGlj' } }] }],
    ]) {
      const doc = await store.save(type, { resourceType: type, subject: { reference: 'Patient/' + p.id },
        date: first, ...details });
      await store.save(type, { ...doc, date: later });
      const [early, live, history] = await Promise.all([
        store.get(type, doc.id, { branch }), store.get(type, doc.id), store.history(type, doc.id, { branch }),
      ]);
      outcomes.push([type, early?.date ?? null, live.date, history.map((entry) => entry.date)]);
    }
    console.log(JSON.stringify({ id: 'T01', outcomes }));
    for (const [type, early, live, history] of outcomes) {
      assert.deepEqual([early, live, history], [first, later, [first]], type);
    }
  } finally { await store.close(); }
});

test('T02 specimen drawn before cutoff, first result available only after issue', async () => {
  const { store } = await openTestStore({ clock: testClock(recorded) });
  try {
    const p = await store.save('Patient', patient());
    const obs = await store.save('Observation', lab(p.id, 1.5, { status: 'final', effectiveDateTime: first, issued: later }));
    const before = await store.fork({ kind: 'sandbox', careCap: cutoff });
    const after = await store.fork({ kind: 'sandbox', careCap: later });
    const values = await Promise.all([before, after].map(async (branch) => {
      const value = await store.get('Observation', obs.id, { branch });
      return value?.valueQuantity.value ?? null;
    }));
    console.log(JSON.stringify({ id: 'T02', before: values[0], after: values[1] }));
    assert.deepEqual(values, [null, 1.5]);
  } finally { await store.close(); }
});
