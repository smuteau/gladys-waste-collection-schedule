// The names kept from before Waste Collection Schedule 3.0 (src/names.js).

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createFakeGladys } from '@gladysassistant/integration-sdk/testing';

import { buildEvents } from '../src/calendar.js';
import { keepNames } from '../src/names.js';
import { cleanCollections } from '../src/schedule.js';

const TYPE_NAMES = {
  general_waste: ['General Waste', 'Ordures ménagères', 'Restmüll', 'Residuos'],
  recyclables: ['Recycling', 'Recyclage', 'Wertstoffe', 'Reciclaje'],
  paper: ['Paper', 'Papier', 'Papier', 'Papel'],
};
const ANSWER = { typeNames: TYPE_NAMES, standardTypes: true, module: 'm', signature: 's' };

/** Collections of some days of January 2027. */
const on = (days, type, more = {}) =>
  days.map((day) => ({ date: `2027-01-${String(day).padStart(2, '0')}`, type, ...more }));
const migrate = (former, raw, before = {}) =>
  keepNames({ signature: 's', raw: former, ...before }, { ...ANSWER, raw });

test('former names: by the label of the provider, several for one standard type', () => {
  const { keptNames, formerNames } = migrate(
    [...on([4], 'Gelbe Tonne'), ...on([5], 'Gelber Sack'), ...on([6], 'Alt &amp; Neu')],
    [
      ...on([4], 'Recycling', { type_id: 'recyclables', label: 'GELBE  Tonne' }),
      ...on([5], 'Recycling', { type_id: 'recyclables', label: 'Gelber Sack' }),
      ...on([6], 'Recycling', { type_id: 'recyclables', label: 'Alt & Neu' }),
    ],
  );
  assert.deepEqual(keptNames, {
    'label:gelbe tonne': 'Gelbe Tonne',
    'label:gelber sack': 'Gelber Sack',
    'label:alt & neu': 'Alt &amp; Neu',
  });
  assert.deepEqual(formerNames, []);
});

test('former names: by a name of the standard type, in any language', () => {
  const { keptNames } = migrate(
    [...on([4, 11], 'Restmüll'), ...on([4, 11], 'Papier')],
    [
      ...on([4, 11], 'General Waste', { type_id: 'general_waste', label: 'RM' }),
      ...on([4, 11], 'Paper', { type_id: 'paper' }),
    ],
  );
  assert.deepEqual(keptNames, { 'label:rm': 'Restmüll', 'id:paper': 'Papier' });
});

test('former names: by the dates both fetches cover, unique on both sides', () => {
  const former = [
    ...on([1, 8, 15, 22], 'Bac noir'),
    ...on([2, 16], 'Bac jaune'),
    ...on([5, 19], 'Bac bleu'),
    ...on([5, 19], 'Bac vert'),
  ];
  const { keptNames, formerNames } = migrate(former, [
    // Fetched later: the first days are gone, others came.
    ...on([8, 15, 22, 29], 'General Waste', { type_id: 'general_waste', label: 'OM' }),
    ...on([16, 30], 'Recycling', { type_id: 'recyclables', label: 'TRI' }),
    ...on([19], 'Paper', { type_id: 'paper', label: 'PAP' }),
  ]);
  assert.deepEqual(keptNames, { 'label:om': 'Bac noir', 'label:tri': 'Bac jaune' });
  // Two former names on the same days: in doubt, the new name.
  assert.deepEqual(formerNames, ['Bac bleu', 'Bac vert']);
});

test('former names: a standard type spread over several labels, by its dates together', () => {
  const { keptNames } = migrate(on([4, 11, 18], 'Bac noir'), [
    ...on([4, 18], 'General Waste', { type_id: 'general_waste', label: 'Tour A' }),
    ...on([11], 'General Waste', { type_id: 'general_waste', label: 'Tour B' }),
  ]);
  assert.deepEqual(keptNames, { 'label:tour a': 'Bac noir', 'label:tour b': 'Bac noir' });
});

test('former names: no dates in common, nothing paired', () => {
  const { keptNames, formerNames } = migrate(
    on([4], 'Bac noir'),
    on([11], 'General Waste', { type_id: 'general_waste', label: 'OM' }),
  );
  assert.deepEqual(keptNames, {});
  assert.deepEqual(formerNames, ['Bac noir']);
});

test('former names: only once, a label seen later still finds its name', () => {
  const raw = on([4], 'General Waste', { type_id: 'general_waste', label: 'OM' });
  const first = migrate([...on([4], 'Bac noir'), ...on([5], 'Sapins')], raw);
  assert.deepEqual(first, { keptNames: { 'label:om': 'Bac noir' }, formerNames: ['Sapins'] });

  const before = { ...first, standardTypes: true, module: 'm', raw };
  const later = migrate(
    raw,
    [
      ...on([11], 'General Waste', { type_id: 'general_waste', label: 'OM' }),
      ...on([12], 'Christmas Trees', { type_id: 'christmas_trees', label: 'Sapins' }),
      ...on([13], 'Paper', { type_id: 'paper', label: 'Cartons' }),
    ],
    before,
  );
  assert.deepEqual(later, {
    keptNames: { 'label:om': 'Bac noir', 'label:sapins': 'Sapins' },
    formerNames: [],
  });
  // The label is gone for a season: the pair stays.
  assert.deepEqual(migrate(raw, raw, { ...before, ...later }), later);
});

test('former names: none for a new schedule, another source or an older library', () => {
  const raw = on([4], 'General Waste', { type_id: 'general_waste', label: 'OM' });
  const none = { keptNames: {}, formerNames: [] };
  assert.deepEqual(migrate([], raw), none);
  assert.deepEqual(migrate(on([4], 'OM'), raw, { signature: 'another address' }), none);
  assert.deepEqual(
    migrate(raw, raw, { standardTypes: true, module: 'other', keptNames: { 'label:om': 'X' } }),
    none,
  );
  assert.deepEqual(
    keepNames({ signature: 's', raw: on([4], 'OM') }, { ...ANSWER, raw, standardTypes: false }),
    none,
  );
});

test('a kept name: the renames, hidden types and event ids of before 3.0', () => {
  const gladys = createFakeGladys();
  // Three labels of one standard type: two had a former name, one is new.
  const raw = [
    ...on([4], 'Papier', { type_id: 'paper', label: 'Zeitungen' }),
    ...on([4], 'Papier', { type_id: 'paper', label: 'Karton' }),
    ...on([4], 'Papier', { type_id: 'paper', label: 'Neu' }),
  ];
  const keptNames = { 'label:zeitungen': 'Zeitungen', 'label:karton': 'Paper' };
  const events = (renames, hidden) =>
    buildEvents(gladys, 'john', {
      slot: '1',
      name: 'Home',
      collections: cleanCollections(
        raw,
        { renames: new Map(renames), hidden: new Set(hidden) },
        '2027-01-01',
        { typeNames: TYPE_NAMES, keptNames },
      ),
    }).map((event) => `${event.external_id.split(':').at(-1)} ${event.name}`);
  // A former name has the id it had; the standard type with the same id gives way.
  assert.deepEqual(events([], []), ['paper Paper', 'paper_std Papier', 'zeitungen Zeitungen']);
  // Hiding "Paper" or the standard type leaves the other former name alone.
  assert.deepEqual(events([], ['zeitungen']), ['paper Paper', 'paper_std Papier']);
  assert.deepEqual(events([], ['papier']), ['paper Paper', 'zeitungen Zeitungen']);
  // A renamed type had the id of its new name.
  assert.deepEqual(events([['zeitungen', 'Bac bleu']], ['papier']), [
    'bac_bleu Bac bleu',
    'paper Paper',
  ]);
});
