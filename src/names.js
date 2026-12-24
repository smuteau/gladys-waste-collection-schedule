// -----------------------------------------------------------------------------
// The waste type names a schedule had before Waste Collection Schedule 3.0,
// kept.
//
// 3.0 gives most sources standard types: what a provider calls "Emballages"
// becomes "Recyclage". The scenes, renames, hidden types and events of a
// schedule set up before go by the former name, so the first fetch with 3.0
// pairs each former name with what the provider sends now:
//   1. the label of the provider, which 3.0 still gives (`label`);
//   2. else a name of the standard type, in any language of Gladys;
//   3. else the dates: the same days, unique on both sides.
// In doubt, the new name. The pairs are kept in the state file, by label and
// not by type: 3.0 groups several former names into one type ("Gelbe Tonne"
// and "Gelber Sack" are both "Recycling"). A former name without a pair is
// remembered: a label seen later (a seasonal collection) may still be it.
// -----------------------------------------------------------------------------

const MAX_NAMES = 100;
const MAX_LENGTH = 300;
const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };

/** A name as compared: without the case, the spacing or HTML entities. */
const comparable = (name) =>
  String(name ?? '')
    .replace(
      /&(?:#(\d{1,6})|#x([0-9a-f]{1,5})|(amp|lt|gt|quot|apos|nbsp));/gi,
      (_, dec, hex, word) =>
        word
          ? ENTITIES[word.toLowerCase()]
          : String.fromCodePoint(dec ? Number(dec) : parseInt(hex, 16)),
    )
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase();

/**
 * @description What identifies a waste type for its provider: the label, else
 * the standard type, else the name.
 * @param {object} entry - A raw collection of the engine.
 * @returns {string} The key.
 */
export function providerKey(entry) {
  const label = comparable(entry?.label);
  if (label) {
    return `label:${label}`;
  }
  return entry?.type_id ? `id:${entry.type_id}` : `label:${comparable(entry?.type)}`;
}

/** The dates of raw collections, by what `keyOf` gives (nothing: left out). */
const datesBy = (raw, keyOf) => {
  const groups = new Map();
  for (const entry of raw ?? []) {
    const key = keyOf(entry);
    if (key && typeof entry.date === 'string') {
      groups.set(key, (groups.get(key) ?? new Set()).add(entry.date));
    }
  }
  return groups;
};

/** First and last date of a map of dates. */
const spanOf = (groups) => {
  const dates = [...groups.values()].flatMap((set) => [...set]).sort();
  return [dates[0], dates.at(-1)];
};

/**
 * @description The groups with the same days in a window, unique on both sides.
 * @param {Map<string, Set<string>>} former - Dates by former name.
 * @param {Map<string, Set<string>>} current - Dates by current group.
 * @param {[string, string]} window - First and last day both fetches cover.
 * @returns {[string, string][]} `[former name, current group]`.
 */
const pairsByDates = (former, current, [from, to]) => {
  const byDays = (groups) => {
    const result = new Map();
    for (const [key, dates] of groups) {
      const days = [...dates].filter((date) => date >= from && date <= to).sort();
      if (days.length > 0) {
        const id = days.join();
        result.set(id, [...(result.get(id) ?? []), key]);
      }
    }
    return result;
  };
  const now = byDays(current);
  return [...byDays(former)]
    .filter(([days, names]) => names.length === 1 && now.get(days)?.length === 1)
    .map(([days, names]) => [names[0], now.get(days)[0]]);
};

/** Pair by label, then by the names of the standard type; fills `kept`. */
const pairByName = (raw, typeNames, formerNames, kept) => {
  const known = new Map();
  for (const name of formerNames) {
    if (!known.has(comparable(name))) {
      known.set(comparable(name), name);
    }
  }
  for (const namesOf of [
    (entry) => [entry.label],
    (entry) => [entry.type, ...(typeNames[entry.type_id] ?? [])],
  ]) {
    const pairs = new Map();
    for (const entry of raw) {
      const key = providerKey(entry);
      const match = namesOf(entry)
        .map(comparable)
        .find((name) => known.has(name));
      if (match && !Object.hasOwn(kept, key)) {
        pairs.set(key, match);
      }
    }
    for (const [key, match] of [...pairs].slice(0, MAX_NAMES)) {
      kept[key] = known.get(match);
    }
    // A name the provider still uses is not looked for under another label.
    for (const match of pairs.values()) {
      known.delete(match);
    }
  }
};

/**
 * @description The former names of a schedule after a fetch.
 * @param {object} before - The slot in the store, before the fetch.
 * @param {object} fetched - The answer.
 * @param {object[]} fetched.raw - Its collections.
 * @param {object} fetched.typeNames - `{ id: [names] }` of its standard types.
 * @param {boolean} fetched.standardTypes - Whether the library has standard types (3.0).
 * @param {string|null} fetched.module - The source.
 * @param {string} fetched.signature - What it was fetched with.
 * @returns {{ keptNames: object, formerNames: string[] }} The former name by
 * providerKey, and the former names without a pair.
 */
export function keepNames(before, { raw, typeNames, standardTypes, module, signature }) {
  const none = { keptNames: {}, formerNames: [] };
  if (!standardTypes) {
    return none;
  }
  if (before.standardTypes) {
    // Already paired. Another address of the same provider keeps its labels.
    if (before.module !== module) {
      return none;
    }
    const keptNames = { ...before.keptNames };
    const formerNames = before.formerNames ?? [];
    pairByName(raw, typeNames, formerNames, keptNames);
    const paired = new Set(Object.values(keptNames));
    return { keptNames, formerNames: formerNames.filter((name) => !paired.has(name)) };
  }
  if (before.signature !== signature || !before.raw?.length) {
    return none;
  }

  const former = datesBy(before.raw, (entry) =>
    String(entry?.type ?? '')
      .trim()
      .slice(0, MAX_LENGTH),
  );
  const keptNames = {};
  pairByName(raw, typeNames, former.keys(), keptNames);

  // By dates, among what is left: per label, then per standard type (a
  // provider may spread one type over several labels). Each pair found leaves
  // fewer candidates to the others.
  const [[formerFrom, formerTo], [from, to]] = [spanOf(former), spanOf(datesBy(raw, providerKey))];
  const window = [formerFrom > from ? formerFrom : from, formerTo < to ? formerTo : to];
  const pairOnce = (keyOf) => {
    const paired = new Set(Object.values(keptNames));
    const left = new Map([...former].filter(([name]) => !paired.has(name)));
    const open = raw.filter((entry) => !Object.hasOwn(keptNames, providerKey(entry)));
    const pairs = pairsByDates(left, datesBy(open, keyOf), window);
    for (const [name, group] of pairs) {
      for (const entry of open) {
        if (keyOf(entry) === group) {
          keptNames[providerKey(entry)] = name;
        }
      }
    }
    return pairs.length > 0;
  };
  while (pairOnce(providerKey) || pairOnce((entry) => entry.type_id)) {
    // until nothing new
  }

  const paired = new Set(Object.values(keptNames));
  return {
    keptNames,
    formerNames: [...former.keys()].filter((name) => !paired.has(name)).slice(0, MAX_NAMES),
  };
}
