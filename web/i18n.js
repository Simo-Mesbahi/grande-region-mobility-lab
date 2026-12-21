import en from './locales/en.js';
import fr from './locales/fr.js';
import lb from './locales/lb.js';
import de from './locales/de.js';
import nlBE from './locales/nl-BE.js';

const catalogs = { en, fr, lb, de, 'nl-BE': nlBE };
const localeTags = { en: 'en-GB', fr: 'fr-FR', lb: 'lb-LU', de: 'de-DE', 'nl-BE': 'nl-BE' };
const languageCodes = new Map(Object.keys(catalogs).map(code => [code.toLowerCase(), code]));
languageCodes.set('nl', 'nl-BE');

// Some browsers omit the Luxembourgish calendar from their ICU data.
const luxembourgishCalendar = {
  months: ['Januar', 'Februar', 'Mäerz', 'Abrëll', 'Mee', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember'],
  shortMonths: ['Jan.', 'Feb.', 'Mäe.', 'Abr.', 'Mee', 'Juni', 'Juli', 'Aug.', 'Sep.', 'Okt.', 'Nov.', 'Dez.'],
  days: ['Méi', 'Dën', 'Mët', 'Don', 'Fre', 'Sam', 'Son'],
};

export function resolveLanguage(requested, saved) {
  return languageCodes.get(requested?.toLowerCase()) ?? languageCodes.get(saved?.toLowerCase()) ?? 'en';
}

export function createI18n(language) {
  const code = resolveLanguage(language);
  const locale = localeTags[code];
  const formatLocales = code === 'lb' ? [locale, 'de-LU', 'de-DE'] : [locale];
  const catalog = catalogs[code];
  const dates = {
    full: new Intl.DateTimeFormat(formatLocales, { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }),
    short: new Intl.DateTimeFormat(formatLocales, { day: 'numeric', month: 'short', timeZone: 'UTC' }),
    compact: new Intl.DateTimeFormat(formatLocales, { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }),
    month: new Intl.DateTimeFormat(formatLocales, { month: 'long', year: 'numeric', timeZone: 'UTC' }),
  };
  const weekday = new Intl.DateTimeFormat(formatLocales, { weekday: 'short', timeZone: 'UTC' });
  const days = code === 'lb' ? luxembourgishCalendar.days : Array.from(
    { length: 7 }, (_, index) => weekday.format(new Date(Date.UTC(2024, 0, index + 1)))
  );
  const integer = new Intl.NumberFormat(formatLocales);
  const numberFormats = new Map();

  function format(value, digits, style) {
    if (value == null) return '—';
    const key = style + digits;
    if (!numberFormats.has(key)) {
      const options = { style, minimumFractionDigits: digits, maximumFractionDigits: digits };
      if (style === 'unit') options.unit = 'minute';
      numberFormats.set(key, new Intl.NumberFormat(formatLocales, options));
    }
    return numberFormats.get(key).format(value);
  }

  function date(value, style = 'full') {
    if (!value) return '—';
    const instant = new Date(value + 'T12:00:00Z');
    if (code !== 'lb') return dates[style].format(instant);
    if (style === 'month') return luxembourgishCalendar.months[instant.getUTCMonth()] + ' ' + instant.getUTCFullYear();
    const names = style === 'full' ? luxembourgishCalendar.months : luxembourgishCalendar.shortMonths;
    const dayMonth = instant.getUTCDate() + '. ' + names[instant.getUTCMonth()];
    return style === 'short' ? dayMonth : dayMonth + ' ' + instant.getUTCFullYear();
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
    date,
    compare: new Intl.Collator(formatLocales, { sensitivity: 'base' }).compare,
  };
}
