export function alertComparison(benchmark, percent) {
  const budget = benchmark.diagnostics?.budgets?.find(item => item.percent === Number(percent));
  if (!budget) return null;
  const { n, missed } = benchmark.splits.test;
  const rows = benchmark.models.filter(model => Object.hasOwn(budget.caught, model.id))
    .map(model => {
      const caught = budget.caught[model.id];
      return {
        id: model.id, name: model.name, caught, falseAlerts: budget.alerts - caught,
        uncaught: missed - caught, recall: missed ? caught / missed : null,
        precision: budget.alerts ? caught / budget.alerts : null,
      };
    }).sort((a,b) => b.caught - a.caught);
  const selected = rows.find(row => row.id === benchmark.champion);
  const reference = rows.find(row => row.id === 'reference');
  if (!selected || !reference) return null;
  return {
    rows, selected, reference, n, missed, alerts: budget.alerts,
    leaders: rows.filter(row => row.caught === rows[0].caught),
  };
}

export function rankErrors(groups, by) {
  return groups.map(group => ({
    ...group, uncaught: group.missed - group.caught, false_alerts: group.alerts - group.caught,
  })).sort((a,b) => b[by] - a[by] || b.n - a.n);
}

export function compareSourceMix(train, test) {
  return [...new Set([...Object.keys(train.sources), ...Object.keys(test.sources)])].map(source => {
    const trainCount = train.sources[source] ?? 0;
    const testCount = test.sources[source] ?? 0;
    const trainShare = trainCount / train.n;
    const testShare = testCount / test.n;
    return { source, trainCount, testCount, trainShare, testShare, change: testShare - trainShare };
  }).sort((a,b) => Math.abs(b.change) - Math.abs(a.change));
}
