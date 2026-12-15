import assert from 'node:assert/strict';
import test from 'node:test';
import {coverRules} from '../scripts/layers/cover_system.mjs';

const row = (y,top) => ({st:{y},top,bottom:top+20});
const rows = [row(100,10),row(200,60),row(330,140)];
const stroke = (t,b) => ({x:30,w:2,t,b});
const rule = (top,bottom) => ({x:30,w:2,top,bottom});
const box = (t,b) => ({l:25,r:35,t,b});

test('reflow a continuous bar into three rows and keep word clearance', () => {
  const parts = [stroke(220,350),stroke(80,120),stroke(120,220)];
  const words = [box(94,110),box(90,100),box(15,22),{...box(32,41),l:31}];
  assert.deepEqual(coverRules(parts,rows,words), [rule(10,90),rule(110,160)]);
  assert.deepEqual(coverRules(parts,rows,[]), [rule(10,160)]);
  assert.deepEqual(parts[1],stroke(80,120));
});

test('separate groups, hidden rows and absent boundaries stay separate', () => {
  assert.deepEqual(coverRules([stroke(80,220),stroke(310,350)],rows,[]),
                   [rule(10,80),rule(140,160)]);
  assert.deepEqual(coverRules([stroke(80,220)],rows.slice(1),[]),[rule(60,80)]);
  assert.deepEqual(coverRules([stroke(80,120)],rows.slice(1),[]),[]);
  assert.deepEqual(coverRules([],rows,[]),[]);
});

test('do not bridge an unrelated staff in a reordered excerpt', () => {
  const reordered = [row(100,10),row(330,60),row(200,140)];
  assert.deepEqual(coverRules([stroke(80,220)],reordered,[]),
                   [rule(10,30),rule(140,160)]);
});
