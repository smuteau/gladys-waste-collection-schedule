// -----------------------------------------------------------------------------
// Collection dates: what the sources return, made usable.
//
// A collection is `{ date: 'YYYY-MM-DD', type: 'Recycling', icon }`, plus
// `typeId` for a standard type of Waste Collection Schedule 3.0. The renames
// and the hidden types of the configuration apply to every schedule (like the
// `customize` of Home Assistant). Only a window around today is kept: some
// sources return several years.
// -----------------------------------------------------------------------------

import { text } from './i18n.js';
import { providerKey } from './names.js';
import { addDays, daysBetween, isDate } from './time.js';

export const HISTORY_DAYS = 35;
export const HORIZON_DAYS = 400;
const MAX_TYPE_LENGTH = 60;
const MAX_TYPE_IDS = 50;
const MAX_TYPE_NAMES = 8;

/**
 * @description A stable key for a waste type, used in external ids. Before
 * Waste Collection Schedule 3.0 the name is all there is (renaming a type
 * gives new ids); a standard type of 3.0 is keyed by its id, whatever the
 * language or the rename.
 * @param {string} type - The type id, else the name (as the source or a rename gives it).
 * @returns {string} `[a-z0-9_]`, at most 40 characters.
 */
export function typeKey(type) {
  const slug = String(type)
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 40)
    .replace(/_+$/, '');
  if (slug) {
    return slug;
  }
  // A type written only with characters that do not reduce to ASCII.
  return `type_${hashOf(type)}`;
}

/**
 * @description A short, stable hash of a text (not cryptographic).
 * @param {string} value - The text.
 * @returns {string} `[a-z0-9]`, at most 7 characters.
 */
export function hashOf(value) {
  let hash = 0;
  for (const char of String(value)) {
    hash = (hash * 31 + char.codePointAt(0)) >>> 0;
  }
  return hash.toString(36);
}

/**
 * @description The names of the standard waste types of a fetch, kept clean.
 * @param {*} value - `type_names` from the engine: `{ id: [names] }`.
 * @returns {object} `{ id: [names] }`, strings only, bounded.
 */
export function cleanTypeNames(value) {
  const result = {};
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return result;
  }
  for (const [id, names] of Object.entries(value).slice(0, MAX_TYPE_IDS)) {
    if (id && Array.isArray(names)) {
      result[id.slice(0, MAX_TYPE_LENGTH)] = names
        .filter((name) => typeof name === 'string' && name.trim())
        .slice(0, MAX_TYPE_NAMES)
        .map((name) => name.trim().slice(0, MAX_TYPE_LENGTH));
    }
  }
  return result;
}

/**
 * @description Apply the configuration to the raw collections of a source.
 * A standard type of Waste Collection Schedule 3.0 also answers to its id and
 * to its names in the languages of Gladys, so a rename or a hidden type keeps
 * working when the language changes. A type that kept its former name
 * (names.js) is that name only, as before 3.0: the renames, the hidden types
 * and the event ids of the schedule were made for it, and several former names
 * may share one standard type.
 * @param {object[]} raw - `[{ date, type, icon, type_id, label }]` from the engine.
 * @param {{ renames: Map, hidden: Set }} customize - From config.js.
 * @param {string} today - `YYYY-MM-DD`.
 * @param {object} [names] - The slot in the store, for its names.
 * @param {object} [names.typeNames] - `{ id: [names] }` of the fetch (cleanTypeNames).
 * @param {object} [names.keptNames] - Former name by providerKey (keepNames).
 * @returns {object[]} Valid, renamed, visible, unique collections, by date then type.
 */
export function cleanCollections(
  raw,
  { renames, hidden },
  today,
  { typeNames = {}, keptNames = {} } = {},
) {
  const from = addDays(today, -HISTORY_DAYS);
  const to = addDays(today, HORIZON_DAYS);
  const seen = new Set();
  const result = [];
  for (const entry of raw ?? []) {
    if (!isDate(entry?.date) || entry.date < from || entry.date > to) {
      continue;
    }
    const kept = keptNames[providerKey(entry)];
    const original = kept ?? String(entry.type ?? '').trim();
    if (!original) {
      continue;
    }
    const typeId =
      !kept && typeof entry.type_id === 'string' && entry.type_id
        ? entry.type_id.slice(0, MAX_TYPE_LENGTH)
        : null;
    const names = [original, ...(typeId ? [typeId, ...(typeNames[typeId] ?? [])] : [])].map(
      (name) => name.toLowerCase(),
    );
    if (names.some((name) => hidden.has(name))) {
      continue;
    }
    const renamed = names.find((name) => renames.has(name));
    const type = (renamed ? renames.get(renamed) : original).slice(0, MAX_TYPE_LENGTH);
    if (hidden.has(type.toLowerCase())) {
      continue;
    }
    const identity = `${entry.date}|${type.toLowerCase()}`;
    if (seen.has(identity)) {
      continue;
    }
    seen.add(identity);
    result.push({
      date: entry.date,
      type,
      icon: typeof entry.icon === 'string' ? entry.icon : null,
      ...(typeId ? { typeId } : {}),
    });
  }
  return result.sort((a, b) => a.date.localeCompare(b.date) || a.type.localeCompare(b.type));
}

/**
 * @description The collection days from today on.
 * @param {object[]} collections - Clean collections.
 * @param {string} today - `YYYY-MM-DD`.
 * @returns {{ date: string, days: number, types: string[], icons: (string|null)[] }[]} By date.
 */
export function upcomingDays(collections, today) {
  const days = new Map();
  for (const collection of collections) {
    if (collection.date < today) {
      continue;
    }
    if (!days.has(collection.date)) {
      days.set(collection.date, {
        date: collection.date,
        days: daysBetween(today, collection.date),
        types: [],
        icons: [],
      });
    }
    const day = days.get(collection.date);
    day.types.push(collection.type);
    day.icons.push(collection.icon);
  }
  return [...days.values()].sort((a, b) => a.date.localeCompare(b.date));
}

/**
 * @description The next collection of each waste type.
 * @param {object[]} collections - Clean collections.
 * @param {string} today - `YYYY-MM-DD`.
 * @returns {Map<string, { date: string, days: number, icon: string|null }>} By type.
 */
export function nextByType(collections, today) {
  const next = new Map();
  for (const collection of collections) {
    if (collection.date < today || next.has(collection.type)) {
      continue;
    }
    next.set(collection.type, {
      date: collection.date,
      days: daysBetween(today, collection.date),
      icon: collection.icon,
    });
  }
  return next;
}

/**
 * @description Every waste type of a list of collections, in a stable order.
 * @param {object[]} collections - Clean collections.
 * @returns {string[]} Types, alphabetical.
 */
export function typesOf(collections) {
  return [...new Set(collections.map((collection) => collection.type))].sort((a, b) =>
    a.localeCompare(b),
  );
}

/**
 * @description The display name of a schedule slot.
 * @param {{ slot: string, name: string|null }} slot - Normalized slot (config.js).
 * @param {string} language - Language code.
 * @returns {string} The name the user gave, or "Schedule <n>".
 */
export function scheduleName(slot, language) {
  return slot.name || text('scheduleDefaultName', language, { slot: slot.slot });
}
