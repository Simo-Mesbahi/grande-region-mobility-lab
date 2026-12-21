import assert from 'node:assert/strict';
import test from 'node:test';

import {summarizeDataset} from '../web/datasets.js';

test('dataset provenance keeps raw records, reconstructed transfers and training examples distinct', () => {
  const report = {
    inputs: [
      {id: 'train-nomade', files: 59, raw_rows: 10_409_031},
      {id: 'infrabel', files: 2, months: ['2026-11', '2026-10']},
    ],
    eda: {paired: 784_716, stations: [{station: 'metz'}], sources: [
      {name: 'Infrabel', n: 513_245},
      {name: 'Train Nomade · SNCF', n: 271_471},
    ]},
    benchmark: {status: 'evaluated', splits: {
      test: {n: 224_092}, calibration: {n: 109_771}, train: {n: 359_677}, selection: {n: 91_176},
    }},
  };

  const dataset = summarizeDataset(report);
  assert.deepEqual(dataset.stages.map(stage => stage.key), ['train', 'calibration', 'selection', 'test']);
  assert.equal(dataset.total, 784_716);
  assert.equal(dataset.training, 359_677);
  assert.equal(dataset.test, 224_092);
  assert.equal(dataset.sources[0].input.raw_rows, 10_409_031);
  assert.equal(dataset.sources[0].transfers, 271_471);
  assert.equal(dataset.sources[1].input.raw_rows, undefined);
  assert.equal(dataset.sources[1].transfers, 513_245);
});

test('station coordinates are listed as geographic metadata without transfer counts', () => {
  const dataset = summarizeDataset({
    inputs: [{id: 'db-timetables', months: ['2026-10', '2026-11']}, {id: 'stations-iris'}],
    eda: {paired: 108_461, sources: [{name: 'Deutsche Bahn · mises à jour archivées', n: 108_461}]},
    benchmark: {status: 'evaluated', splits: {train: {n: 68_340}}},
  });

  assert.equal(dataset.sources[0].role, 'archivedRevisions');
  assert.equal(dataset.sources[0].transfers, 108_461);
  assert.equal(dataset.sources[1].role, 'geographicReference');
  assert.equal(dataset.sources[1].transfers, undefined);
  assert.equal(summarizeDataset({benchmark: {status: 'pending'}}), null);
});
