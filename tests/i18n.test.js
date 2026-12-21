import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';

import {createI18n, resolveLanguage} from '../web/i18n.js';
import en from '../web/locales/en.js';
import fr from '../web/locales/fr.js';
import lb from '../web/locales/lb.js';
import de from '../web/locales/de.js';
import nlBE from '../web/locales/nl-BE.js';

const catalogs = { en, fr, lb, de, 'nl-BE': nlBE };
const placeholders = text => [...text.matchAll(/\{(\w+)\}/g)].map(([,name]) => name).sort();

test('English is the default and an explicit link overrides the saved preference', () => {
  assert.equal(resolveLanguage(), 'en');
  assert.equal(resolveLanguage('fr', 'lb'), 'fr');
  assert.equal(resolveLanguage('NL-be', 'fr'), 'nl-BE');
  assert.equal(resolveLanguage('nl'), 'nl-BE');
  assert.equal(resolveLanguage('unsupported', 'de'), 'de');
  assert.equal(resolveLanguage('unsupported', 'also-unsupported'), 'en');
});

test('all sections use complete catalogs with matching interpolation fields', () => {
  const html = readFileSync(new URL('../web/index.html', import.meta.url), 'utf8');
  const staticKeys = [...html.matchAll(/data-i18n(?:-[a-z-]+)?="([^"]+)"/g)].map(([,key]) => key);
  const keys = Object.keys(en).sort();
  for (const [language, catalog] of Object.entries(catalogs)) {
    assert.deepEqual(Object.keys(catalog).sort(), keys, language);
    for (const key of staticKeys) assert.ok(Object.hasOwn(catalog, key), language + ' ' + key);
    for (const key of keys) {
      assert.ok(catalog[key].trim(), language + ' ' + key);
      assert.deepEqual(placeholders(catalog[key]), placeholders(en[key]), language + ' ' + key);
    }
  }
});

test('dynamic labels use the selected language and format data in that locale', () => {
  const enUI = createI18n('en');
  const frUI = createI18n('fr');
  const deUI = createI18n('de');
  const lbUI = createI18n('lb');
  const nlUI = createI18n('nl-BE');
  assert.equal(enUI.t('routeArrival', { time: '07:36' }), 'Arrival at 07:36');
  assert.equal(frUI.t('routeArrival', { time: '07:36' }), 'Arrivée à 07:36');
  assert.equal(deUI.t('routeArrival', { time: '07:36' }), 'Ankunft um 07:36');
  assert.equal(lbUI.t('routeArrival', { time: '07:36' }), 'Arrivée um 07:36');
  assert.equal(nlUI.t('routeArrival', { time: '07:36' }), 'Aankomst om 07:36');
  assert.equal(enUI.fixed(0.043, 4), '0.0430');
  assert.equal(deUI.fixed(0.043, 4), '0,0430');
  assert.equal(lbUI.date('2026-03-21'), '21. Mäerz 2026');
  assert.equal(lbUI.date('2026-12-21', 'compact'), '21. Dez. 2026');
  assert.deepEqual(lbUI.days.slice(0, 3), ['Méi', 'Dën', 'Mët']);
  assert.equal(lbUI.fixed(0.043, 4), '0,0430');
  assert.equal(nlUI.date('2026-12-21'), '21 december 2026');
  assert.equal(frUI.t('feed.future', {}, 'New provider'), 'New provider');
  assert.equal(frUI.minutes(null), '—');
});
