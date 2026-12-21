import test from 'node:test';
import assert from 'node:assert/strict';
import {plan} from '../web/router.js';

const network={
  stops:[['Arlon',5.81,49.68,0],['Luxembourg',6.13,49.60,1],['Howald',6.13,49.57,2]],
  labels:[['IC','train','SNCB','Luxembourg'],['T1','tram','Luxtram','Howald']],
  edges:[
    [500,950,0,1,1,0,1,1],
    [1100,1200,1,2,2,1,1,1],
    [1250,1500,1,2,3,1,1,1]
  ]
};

test('a short transfer is rejected while a later connection is routed',()=>{
  const journey=plan(network,0,2,300);
  assert.equal(journey.time,1500);
  assert.equal(journey.steps.length,2);
});

test('a through journey remains on board when alighting is prohibited',()=>{
  const through={...network,edges:[[500,600,0,1,1,0,1,0],[650,790,1,2,1,0,0,1]]};
  const journey=plan(through,0,2,300);
  assert.equal(journey.steps.length,1);
  assert.equal(journey.steps[0].arr,790);
});

test('a board-only final stop cannot be returned as an arrival',()=>{
  const incomplete={...network,edges:[[500,600,0,1,1,0,1,0]]};
  assert.equal(plan(incomplete,0,1,300),null);
});
