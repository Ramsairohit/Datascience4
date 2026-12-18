import {example, infer, shift} from './predict.mjs';
const $=id=>document.getElementById(id), show=(id,value)=>{$(id).textContent=value};
const fmt=d=>new Date(d+'T12:00:00Z').toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'});
const mw=v=>Math.round(v).toLocaleString('en-IN')+' MW';
let model, custom=false, download, lastChart;
function plot(values, target, forecast, upper, actual) {
  const width=window.innerWidth<600 ? 443 : 900, height=230;
  const left=60, right=width-21, vals=[...values,forecast,upper,actual??forecast];
  const pad=Math.max(100,(Math.max(...vals)-Math.min(...vals))*.15);
  const low=Math.max(0,Math.floor((Math.min(...vals)-pad)/100)*100), high=Math.ceil((Math.max(...vals)+pad)/100)*100;
  const x=i=>left+(right-left)*i/29, y=v=>height-34-181*(v-low)/(high-low);
  const svg=$('plot');
  svg.setAttribute('viewBox','0 0 '+width+' '+height);
  svg.replaceChildren();
  function add(tag,attrs,txt) {
    const el=document.createElementNS('http://www.w3.org/2000/svg',tag);
    for (const [k,v] of Object.entries(attrs)) el.setAttribute(k,v);
    if(txt!==undefined) el.textContent=txt;
    svg.append(el);
    return el;
  }
  const font={'font-size':13,fill:'#496875'};
  for(let i=0;i<=4;i++) {
    const v=low+(high-low)*i/4;
    add('line',{x1:left,x2:right,y1:y(v),y2:y(v),stroke:'#dbe6e6'});
    add('text',{x:left-6,y:y(v)+4,'text-anchor':'end',...font},Math.round(v).toLocaleString('en-IN'));
  }
  for(const i of [0,7,14,21,29]) {
    add('text',{x:x(i),y:220,'text-anchor':i===29?'end':i===0?'start':'middle',...font},fmt(shift(target,i-29)).slice(0,-5));
  }
  const points=values.map((v,i)=>x(i)+','+y(v)).join(' ');
  add('polygon',{points:left+',196 '+points+' '+x(27)+',196',fill:'#e3f3ed'});
  add('polyline',{points,fill:'none',stroke:'#007962','stroke-width':2.5,'stroke-linejoin':'round'});
  for (const [v,color] of [[forecast,'#112f3b'],[upper,'#964a19']]) {
    add('line',{x1:x(27),y1:y(values.at(-1)),x2:right,y2:y(v),stroke:color,'stroke-width':2,'stroke-dasharray':'4 3'});
    add('circle',{cx:right,cy:y(v),r:4.5,fill:color});
  }
  if(actual!==null) add('circle',{cx:right,cy:y(actual),r:6,fill:'none',stroke:'#007962','stroke-width':2});
}
function dateRange() {
  const target=$('date').value;
  show('dates',target ? fmt(shift(target,-29))+' to '+fmt(shift(target,-2))+'.':'');
}
function run() {
  $('error').hidden=true;
  try{
    const region=$('region').value, target=$('date').value;
    if(!target || !$('date').validity.valid) throw Error('Choose a forecast date within the available range.');
    const input=example(model,region,target);
    if(custom){
      const parts=$('readings').value.trim().split(/[,\s]+/);
      if(parts.length!==28 || parts.some(v=>!/^\d+(\.\d+)?$/.test(v))) throw Error('Enter exactly 28 numbers, oldest first.');
      Object.keys(input).forEach((day,i)=>{input[day]=Number(parts[i]);});
    }
    const {forecast,upper,values,baseline}=infer(model,region,target,input);
    const actual=custom?null:model.history[target][model.regions.indexOf(region)];
    show('point',mw(forecast));show('upper',mw(upper));show('baseline',mw(baseline));
    show('actual',custom?'Unavailable':mw(actual));
    show('miss',custom?'Custom scenario':mw(Math.abs(actual-forecast))+(actual>forecast?' under':' over'));
    show('target',fmt(target)+' · '+region);
    show('heading',region+' · 28-day history');
    show('cutoff','Readings through '+fmt(shift(target,-2))+'. Forecast issued on '+fmt(shift(target,-1))+' for '+fmt(target)+'.');
    const gap=actual-upper;
    $('note').classList.toggle('alert',!custom && gap>0);
    show('note',custom?'Scenario based on your inputs. This model was calibrated through June 2023. Later conditions can change its accuracy.':
      gap>0?'The recorded peak exceeded the upper estimate by '+mw(gap)+'. Review the coverage of recent forecasts.':
      'The upper estimate covered this peak by '+mw(-gap)+'. Compare regional coverage before relying on this scenario.');
    const score=model.regional[region];
    show('quality',region+' had '+score.wape_pct.toFixed(2)+'% weighted absolute percentage error and '+score.upper_coverage_pct.toFixed(1)+'% upper coverage. Across eight regions, the model reduced weighted error by '+model.gain.toFixed(2)+'% versus the blended baseline from July 2023 through April 2024.');
    $('results').hidden=false;
    lastChart=[values,target,forecast,upper,actual];plot(...lastChart);
    download={region,target,version:model.version,mode:custom?'custom':'historical',forecast_mw:forecast,upper_mw:upper,baseline_mw:baseline,actual_mw:actual};
  }catch(e){$('results').hidden=true;show('error',e.message);$('error').hidden=false;}
}
function invalidate() {
  $('results').hidden=true;$('error').hidden=true;dateRange();
  show('quality','Run a forecast to compare the historical error for this region.');
}
function mode(next) {
  if(next && !custom){
    const d=$('date').validity.valid?$('date').value:model.last;
    $('date').value=d;
    $('readings').value=Object.values(example(model,$('region').value,d)).join(', ');
  }
  custom=next;
  $('date').max=custom?'2100-01-01':model.last;
  if(!custom && !$('date').validity.valid) $('date').value=model.last;
  $('manual').hidden=!custom;$('incident').hidden=custom;
  $('archive').setAttribute('aria-pressed',String(!custom));$('custom').setAttribute('aria-pressed',String(custom));
  dateRange();run();
}
try{
  const [res,release]=await Promise.all(['model.json','release.json'].map(f=>fetch('./'+f,{cache:'no-store'})));
  if(!res.ok || !release.ok) throw Error('Release unavailable.');
  model=await res.json();
  if(model.version!==(await release.json()).version) throw Error('Deployment in progress.');
  $('loading').hidden=true;$('desk').hidden=false;show('version',model.version.slice(0,8));
  for(const r of model.regions) $('region').add(new Option(r,r));
  $('region').value='Maharashtra';$('date').min=model.first;$('date').value=model.last;
  $('date').oninput=invalidate;
  $('region').onchange=$('date').onchange=()=>custom?invalidate():run();
  $('archive').onclick=()=>mode(false);$('custom').onclick=()=>mode(true);
  $('readings').oninput=invalidate;$('run').onclick=run;
  $('incident').onclick=()=>{$('region').value='Gujarat';$('date').value='2023-09-01';run();};
  $('download').onclick=()=>{
    const link=document.createElement('a');
    link.href=URL.createObjectURL(new Blob([JSON.stringify(download,null,2)],{type:'application/json'}));
    link.download='peakcast-'+download.target+'.json';link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  };
  window.addEventListener('resize',()=>{if(lastChart)plot(...lastChart);});
  mode(false);
}catch(e){$('desk').hidden=true;$('loading').hidden=false;show('loading','Unable to load this release. Refresh to try again or use the Backtest link.');}
