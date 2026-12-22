import assert from 'node:assert/strict';
import test from 'node:test';
import {alertComparison, compareSourceMix, rankErrors} from '../web/insights.js';

test('the alert leader and validated model are independent at a common workload', () => {
  const benchmark = {
    champion: 'lightgbm_native',
    splits: {test: {n: 100, missed: 12}},
    models: ['reference', 'lightgbm_native', 'xgboost', 'catboost'].map(id => ({id, name: id})),
    diagnostics: {budgets: [
      {percent: 5, alerts: 5, caught: {reference: 3, lightgbm_native: 4, xgboost: 4, catboost: 2}},
      {percent: 10, alerts: 10, caught: {reference: 4, lightgbm_native: 6, xgboost: 8, catboost: 7}},
    ]},
  };
  const ten = alertComparison(benchmark, '10');
  assert.equal(ten.alerts,10);
  assert.equal(ten.selected.id,'lightgbm_native');
  assert.deepEqual(ten.leaders.map(row=>row.id),['xgboost']);
  assert.equal(ten.selected.uncaught,6);
  assert.equal(ten.selected.falseAlerts,4);
  assert.equal(ten.selected.precision,.6);
  assert.deepEqual(alertComparison(benchmark,5).leaders.map(row=>row.id),['lightgbm_native','xgboost']);
  assert.equal(alertComparison({diagnostics: undefined},10),null);
});

test('error ranking switches between unflagged misses and false alerts', () => {
  const groups = [{name:'a',n:150,missed:40,alerts:20,caught:18},
                  {name:'b',n:200,missed:25,alerts:44,caught:23}];
  assert.equal(rankErrors(groups,'uncaught')[0].name,'a');
  assert.equal(rankErrors(groups,'false_alerts')[0].name,'b');
  assert.equal(rankErrors(groups,'false_alerts')[0].false_alerts,21);
  assert.equal(Object.hasOwn(groups[0],'uncaught'),false);
});

test('source shares use each split denominator and preserve a source absent from training', () => {
  const rows = compareSourceMix({n:100,sources:{Infrabel:97,SNCF:3}},
                                {n:50,sources:{Infrabel:18,SNCF:30,DB:2}});
  const infrabel = rows.find(row=>row.source==='Infrabel');
  assert.equal(infrabel.trainShare,.97);
  assert.equal(infrabel.testShare,.36);
  assert.equal(rows.find(row=>row.source==='DB').trainCount,0);
});
