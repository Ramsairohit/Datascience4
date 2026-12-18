// All calendar operations are UTC date arithmetic over ISO dates, independent of the visitor's timezone.
export function shift(day, offset) {
  const d = new Date(day + 'T00:00:00Z');
  if (!Number.isFinite(+d) || d.toISOString().slice(0,10) !== day) throw Error('Enter a valid calendar date.');
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0,10);
}
export const daysFor = day => Array.from({length:28}, (_,i) => shift(day,i-29));
export function example(m, region, day) {
  const j = m.regions.indexOf(region);
  return Object.fromEntries(daysFor(day).map(d => [d,m.history[d]?.[j]]));
}
// Follow NumPy's small-array pairwise sum for the 14 and 28 day statistics.
function mean(a) {
  if (a.length<8) return a.reduce((s,v)=>s+v,0)/a.length;
  const p=a.slice(0,8);
  let j=8;
  for (; j+7<a.length; j+=8) for(let i=0;i<8;i++)p[i]+=a[j+i];
  let total=((p[0]+p[1])+(p[2]+p[3]))+((p[4]+p[5])+(p[6]+p[7]));
  for (;j<a.length;j++)total+=a[j];
  return total/a.length;
}
const std = a => {
  const mu = mean(a);
  return Math.sqrt(mean(a.map(v => (v-mu)**2)));
};
export function infer(m, region, target, history) {
  const days = daysFor(target), names = Object.keys(history);
  if (!m.regions.includes(region) || target < m.first || target > '2100-01-01') throw Error('Choose a supported region and date.');
  if (names.length < 26 || names.some(d=>!days.includes(d)) ||
      [days[0],days[27],shift(target,-7)].some(d=>!Object.hasOwn(history,d))) throw Error('History must include D−29, D−7 and D−2 and cover at least 26 days.');
  const values=[];
  for (const d of days) {
    const v=Object.hasOwn(history,d) ? history[d] : values.at(-1);
    if (!Number.isFinite(v) || v < 1 || v>100000) throw Error('Use peak values between 1 and 100,000 MW.');
    values.push(v);
  }
  const scale=mean(values.slice(-7)), z=values.map(v=>v/scale);
  const date=new Date(target+'T00:00:00Z'), dow=(date.getUTCDay()+6)%7;
  const annual=m.annual[(date-Date.UTC(date.getUTCFullYear(),0,1))/86400000];
  const x=[...m.lags.map(k=>z.at(1-k)),mean(z.slice(-3)),mean(z.slice(-14)),mean(z),
    std(z.slice(-7)),std(z),28-names.length,...annual,
    ...Array.from({length:7},(_,i)=>Number(i===dow)),...m.regions.map(r=>Number(r===region))];
  if (x.length!==m.features.length) throw Error('Feature schema mismatch.');
  let p=m.intercept;
  if (m.family==='boost') {
    for (const tree of m.trees) {
      let node=tree[0];
      while (node.length>1) node=tree[x[node[0]]<=node[1]?node[2]:node[3]];
      p+=node[0];
    }
  } else if (m.family==='ridge') p+=m.coef.reduce((s,c,i)=>s+c*x[i],0);
  else throw Error('Unsupported model.');
  const forecast=Math.max(0,p*scale);
  const upper=forecast+scale*m.calibration[region];
  if (!Number.isFinite(upper)) throw Error('Invalid model output.');
  return {forecast,upper,values,baseline:(values.at(-1)+values.at(-6))/2};
}
