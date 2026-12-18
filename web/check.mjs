import fs from 'node:fs';
import assert from 'node:assert/strict';
import {infer,example,shift} from './predict.mjs';

const m=JSON.parse(fs.readFileSync('dist/model.json','utf8'));
const lines=fs.readFileSync('reports/holdout.csv','utf8').trim().split(/\r?\n/).slice(1);
assert.equal(lines.length,2424);
let maxErr=0;
for(const line of lines) {
  const [day,region,actual,point,upper,baseline]=line.split(',');
  const values=example(m,region,day);
  assert.equal(m.history[day][m.regions.indexOf(region)],Number(actual));
  const pred=infer(m,region,day,values);
  for (const [got,want] of [[pred.forecast,point],[pred.upper,upper],[pred.baseline,baseline]]) {
    const e=Math.abs(got-Number(want)); maxErr=Math.max(maxErr,e);
    assert.ok(e<0.01, `Mismatch on ${day} ${region} expected ${want}, received ${got}`);
  }
}
const region=m.regions[0], day=m.last, h=example(m,region,day);
assert.throws(()=>infer(m,region,day,{...h,[day]:9000}));
assert.throws(()=>infer(m,region,day,{...h,[shift(day,-2)]:null}));
assert.throws(()=>infer(m,region,day,{...h,[shift(day,-2)]:true}));
assert.throws(()=>infer(m,region,'2024-02-31',h));
assert.ok(infer(m,region,day,Object.fromEntries(Object.entries(h).map(([d,v])=>[d,v*1.1]))).forecast>0);
console.log('Matched browser and Python outputs on',lines.length,'rows. Maximum MW difference:',maxErr);
