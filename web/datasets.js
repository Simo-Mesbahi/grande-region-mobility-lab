const timingEvidence = new Map([
  ['train-nomade', {series: 'Train Nomade · SNCF', role: 'observedTimings'}],
  ['infrabel', {series: 'Infrabel', role: 'observedTimings'}],
  ['db-timetables', {series: 'Deutsche Bahn · mises à jour archivées', role: 'archivedRevisions'}],
]);

const stageOrder = ['train', 'calibration', 'selection', 'test'];
const sourceBySeries = new Map([...timingEvidence].map(([id,evidence]) => [evidence.series,id]));

export const sourceIdForSeries = series => sourceBySeries.get(series);

export function summarizeDataset(report) {
  if (report?.benchmark?.status !== 'evaluated') return null;

  const stages = stageOrder.flatMap(key => {
    const split = report.benchmark.splits?.[key];
    return split && Number.isFinite(split.n) ? [{key, ...split}] : [];
  });
  const statsBySeries = new Map((report.eda?.sources ?? []).map(source => [source.name, source]));
  const sources = (report.inputs ?? []).map(input => {
    const evidence = timingEvidence.get(input.id);
    const stats = statsBySeries.get(evidence?.series);
    return {
      input,
      role: evidence?.role ?? (input.id === 'stations-iris' ? 'geographicReference' : 'inputSource'),
      transfers: stats?.n,
    };
  });
  return {
    sources,
    stages,
    total: stages.reduce((sum, stage) => sum + stage.n, 0),
    reconstructed: report.eda?.paired,
    stations: report.eda?.stations?.length,
    training: report.benchmark.splits?.train?.n,
    test: report.benchmark.splits?.test?.n,
  };
}
