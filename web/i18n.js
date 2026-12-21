import en from './locales/en.js';
import fr from './locales/fr.js';
import lb from './locales/lb.js';
import de from './locales/de.js';
import nlBE from './locales/nl-BE.js';

const catalogs = { en, fr, lb, de, 'nl-BE': nlBE };
const localeTags = { en: 'en-GB', fr: 'fr-FR', lb: 'lb-LU', de: 'de-DE', 'nl-BE': 'nl-BE' };
const languageCodes = new Map(Object.keys(catalogs).map(code => [code.toLowerCase(), code]));
languageCodes.set('nl', 'nl-BE');

export function resolveLanguage(requested, saved) {
  return languageCodes.get(requested?.toLowerCase()) ?? languageCodes.get(saved?.toLowerCase()) ?? 'en';
}

export function createI18n(language) {
  const code = resolveLanguage(language);
  const locale = localeTags[code];
  const catalog = catalogs[code];
  const dates = {
    full: new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }),
    short: new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short', timeZone: 'UTC' }),
    compact: new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }),
  };
  const weekday = new Intl.DateTimeFormat(locale, { weekday: 'short', timeZone: 'UTC' });
  const days = Array.from({ length: 7 }, (_, index) => weekday.format(new Date(Date.UTC(2024, 0, index + 1))));
  const integer = new Intl.NumberFormat(locale);
  const numberFormats = new Map();

  function format(value, digits, style) {
    if (value == null) return '—';
    const key = style + digits;
    if (!numberFormats.has(key)) {
      const options = { style, minimumFractionDigits: digits, maximumFractionDigits: digits };
      if (style === 'unit') options.unit = 'minute';
      numberFormats.set(key, new Intl.NumberFormat(locale, options));
    }
    return numberFormats.get(key).format(value);
  }

  return {
    code,
    locale,
    days,
    t(key, values = {}, fallback = key) {
      const english = Object.hasOwn(en, key) ? en[key] : fallback;
      const message = Object.hasOwn(catalog, key) ? catalog[key] : english;
      return message.replace(/\{(\w+)\}/g, (original, name) => values[name] ?? original);
    },
    n: value => value == null ? '—' : integer.format(value),
    fixed: (value, digits = 3) => format(value, digits, 'decimal'),
    pct: (value, digits = 1) => format(value, digits, 'percent'),
    minutes: (value, digits = 1) => format(value, digits, 'unit'),
    date: (value, style = 'full') => value ? dates[style].format(new Date(value + 'T12:00:00Z')) : '—',
    compare: new Intl.Collator(locale, { sensitivity: 'base' }).compare,
  };
}
