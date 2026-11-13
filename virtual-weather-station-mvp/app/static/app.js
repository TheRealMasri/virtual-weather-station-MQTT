/* Browser-side dashboard. No framework, build step, or external chart library. */
'use strict';
const $ = id => document.getElementById(id);
const cfg = {
  temperature_c: { unit:'°C', color:'#bdf477', digits:1, label:'Temperature' },
  humidity_pct: { unit:'%', color:'#75b9ff', digits:1, label:'Humidity' },
  pressure_hpa: { unit:'hPa', color:'#ba9aff', digits:1, label:'Pressure' }
};
let hours = 1;
let metric = 'temperature_c';
let rows = [];
let status = null;
let lastSuccessfulFetch = 0;
let refreshing = false;

function formatNumber(num, digits=1) {
  return Number.isFinite(Number(num)) ? Number(num).toFixed(digits) : '—';
}
function timeLabel(iso, withSeconds = false) {
  if (!iso) return '—';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return '—';
  return dt.toLocaleTimeString([], {hour:'2-digit', minute:'2-digit', ...(withSeconds ? {second:'2-digit'} : {})});
}
function relativeTime(iso) {
  if (!iso) return 'No data';
  const diff = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (!Number.isFinite(diff)) return '—';
  if (diff < 10) return 'Just now';
  if (diff < 60) return `${diff}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  return `${Math.floor(diff / 3600)}h ago`;
}
function qualitativeTemp(temp) {
  if (temp >= 30) return 'Very warm simulated conditions';
  if (temp >= 24) return 'Warm simulated conditions';
  if (temp < 13) return 'Cool simulated conditions';
  return 'Comfortable simulated conditions';
}
function safeText(value) {
  return String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
async function request(url, opts) {
  const response = await fetch(url, {cache:'no-store', ...opts});
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === 'string' ? body.detail : `HTTP ${response.status}`);
  }
  return response.json();
}
function renderMetrics(latest, history) {
  if (!latest) return;
  $('hero-temp').textContent = formatNumber(latest.temperature_c);
  $('hero-description').textContent = qualitativeTemp(latest.temperature_c);
  $('hero-humidity').textContent = `${formatNumber(latest.humidity_pct)}%`;
  $('hero-pressure').textContent = `${formatNumber(latest.pressure_hpa)} hPa`;
  $('temperature-val').textContent = formatNumber(latest.temperature_c);
  $('humidity-val').textContent = formatNumber(latest.humidity_pct);
  $('pressure-val').textContent = formatNumber(latest.pressure_hpa);
  $('last-updated').textContent = relativeTime(latest.recorded_at);
  $('station-last-sample').textContent = relativeTime(latest.recorded_at);
  $('active-scenario').textContent = status?.scenarios?.[latest.scenario] || latest.scenario;
  $('temperature-caption').textContent = `${formatNumber(latest.temperature_c < 25 ? 25 - latest.temperature_c : latest.temperature_c - 25)}°C from 25°C`;
  $('humidity-caption').textContent = latest.humidity_pct >= 70 ? 'High relative humidity' : latest.humidity_pct < 35 ? 'Low relative humidity' : 'Within typical range';
  $('pressure-caption').textContent = latest.pressure_hpa < 1000 ? 'Lower atmospheric pressure' : 'Pressure within typical range';
  const tail = history.slice(-45);
  for (const [key, id] of [['temperature_c','spark-temperature'],['humidity_pct','spark-humidity'],['pressure_hpa','spark-pressure']]) {
    renderSparkline($(id), tail.map(r => Number(r[key])), cfg[key].color);
  }
}
function svgLine(values, w, h, padding=6) {
  if (values.length < 2) return '';
  const lo = Math.min(...values), hi = Math.max(...values);
  const range = Math.max(hi - lo, 0.5);
  return values.map((value,i)=>{
    const x = padding + i * ((w - 2*padding)/(values.length-1));
    const y = h - padding - (value - lo)/range*(h - 2*padding);
    return `${i===0?'M':'L'}${x.toFixed(2)} ${y.toFixed(2)}`;
  }).join(' ');
}
function renderSparkline(svg, values, color) {
  if (values.length < 2) {svg.innerHTML='';return;}
  const path = svgLine(values,104,38,3);
  svg.innerHTML = `<path d="${path}" fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>`;
}
function renderChart(data) {
  const svg = $('trend-chart'), key = metric, color = cfg[key].color;
  const width = 740, height = 265, left=52, right=17, top=16, bottom=40;
  const innerW=width-left-right, innerH=height-top-bottom;
  if (data.length < 2) {
    svg.innerHTML = `<text x="370" y="130" fill="#9caec3" text-anchor="middle" font-size="13">Collecting readings…</text>`;
    return;
  }
  const vals = data.map(row => Number(row[key]));
  const lo=Math.min(...vals), hi=Math.max(...vals);
  const spread=Math.max(hi-lo, key==='pressure_hpa'?0.7:2);
  const min=lo-spread*.2, max=hi+spread*.2;
  const plot = (v,i) => [left + i/(vals.length-1)*innerW, top+(max-v)/(max-min)*innerH];
  let grid='';
  for(let i=0;i<5;i++) {
    const y=top+(innerH*i/4), value=max-(max-min)*i/4;
    grid += `<line x1="${left}" y1="${y}" x2="${width-right}" y2="${y}" stroke="#304057" stroke-dasharray="3 6" stroke-width=".85"/>`;
    grid += `<text x="${left-12}" y="${y+4}" text-anchor="end" fill="#8698af" font-size="11">${value.toFixed(1)}</text>`;
  }
  const path = vals.map((v,i)=>{const p=plot(v,i);return `${i===0?'M':'L'}${p[0].toFixed(2)},${p[1].toFixed(2)}`;}).join(' ');
  const first=plot(vals[0],0), last=plot(vals[vals.length-1],vals.length-1);
  const area=`${path} L${last[0]},${top+innerH} L${first[0]},${top+innerH} Z`;
  let timeMarks='';
  for(let i=0;i<5;i++){
    const index=Math.round(i*(data.length-1)/4);
    const x=left+i*innerW/4;
    timeMarks += `<text x="${x}" y="${height-11}" text-anchor="middle" font-size="11" fill="#91a1b8">${safeText(timeLabel(data[index].recorded_at))}</text>`;
  }
  svg.innerHTML = `<defs><linearGradient id="trendGradient" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${color}" stop-opacity=".29"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>${grid}<path d="${area}" fill="url(#trendGradient)"/><path d="${path}" fill="none" stroke="${color}" stroke-width="2.75" stroke-linejoin="round" stroke-linecap="round"/><circle cx="${last[0]}" cy="${last[1]}" r="4.5" fill="${color}" stroke="#162336" stroke-width="2"/>${timeMarks}`;
}
function renderRecent(recent) {
  $('telemetry-rows').innerHTML = recent.length ? recent.slice(0,8).map(row=>`<tr><td>${safeText(timeLabel(row.recorded_at,true))}</td><td>${safeText(row.device_id)}</td><td>${formatNumber(row.temperature_c)}°</td><td>${formatNumber(row.humidity_pct)}%</td><td>${formatNumber(row.pressure_hpa)}</td><td>#${Number(row.sequence)}</td></tr>`).join('') : `<tr><td colspan="6" class="empty-table">No sensor readings yet</td></tr>`;
}
function renderSummary(summary) {
  $('samples-24h').textContent = summary.count ?? '—';
  if (!summary.count) return;
  $('temp-range').textContent = `${formatNumber(summary.min.temperature_c)}° to ${formatNumber(summary.max.temperature_c)}°C`;
  const change = Number(summary.pressure_change_hpa);
  $('pressure-trend').textContent = `${change > 0?'+':''}${change.toFixed(2)} hPa`;
}
function renderAlerts(alerts) {
  $('alerts').innerHTML = alerts.length ? alerts.slice(0,4).map(a => `<div class="alert-entry"><strong>${safeText(a.alert_type.replaceAll('_',' '))}</strong>${safeText(a.detail)}</div>`).join('') : 'No anomalies detected';
  $('alerts').className = alerts.length?'':'alert-empty';
}
function updateConnection() {
  const alive=Date.now()-lastSuccessfulFetch<15000;
  $('connection-status').textContent = alive ? 'Live stream' : 'Offline / reconnecting';
  $('connection-status').parentElement.style.color = alive ? '#bbf76b' : '#ffc3a4';
}
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const [latest, history, recent, summary, alerts, meta] = await Promise.all([
      request('/api/v1/latest'),request(`/api/v1/history?hours=${hours}`),
      request('/api/v1/recent?limit=8'),request('/api/v1/summary?hours=24'),
      request('/api/v1/alerts?limit=4'),request('/api/v1/meta')
    ]);
    status=meta; rows=history;
    $('device-id').textContent=meta.device_id;
    $('sample-interval').textContent=meta.sample_interval_seconds;
    $('transport-label').textContent=meta.transport==='mqtt' ? (meta.mqtt_connected ? 'MQTT broker connected' : 'MQTT broker offline') : 'HTTP internal simulator';
    $('transport-chip').textContent=meta.transport==='mqtt' ? 'MQTT → API' : 'HTTP API';
    $('reading-total').textContent=`${history.length} readings`;
    $('chart-window').textContent=hours<1?'Last 15 minutes':`Last ${hours} hour${hours===1?'':'s'}`;
    if (latest) renderMetrics(latest,history);
    renderChart(history);renderRecent(recent);renderSummary(summary);renderAlerts(alerts);
    lastSuccessfulFetch=Date.now();
    updateConnection();
  }catch(err) {
    updateConnection();
    console.error('Dashboard refresh failed:',err);
  }finally {refreshing=false;}
}
function initialize() {
  $('time-controls').addEventListener('click',e=>{
    const btn=e.target.closest('button[data-hours]');if(!btn)return;
    hours=Number(btn.dataset.hours);
    $('time-controls').querySelectorAll('button').forEach(b=>b.classList.toggle('selected',b===btn));
    refresh();
  });
  $('chart-tabs').addEventListener('click',e=>{
    const btn=e.target.closest('button[data-metric]');if(!btn)return;
    metric=btn.dataset.metric;
    $('chart-tabs').querySelectorAll('button').forEach(b=>b.classList.toggle('active',b===btn));
    renderChart(rows);
  });
  $('apply-scenario').addEventListener('click',async ()=>{
    const btn=$('apply-scenario'), notice=$('control-notice');
    const key=$('admin-key').value;
    if (!key) { notice.textContent='Enter your admin key first (see README).';notice.className='error';return; }
    btn.disabled=true;btn.style.opacity='.6';
    try {
      const result=await request('/api/v1/scenario',{method:'POST',headers:{'Content-Type':'application/json','X-API-Key':key},body:JSON.stringify({scenario:$('scenario-select').value})});
      notice.className='success';notice.textContent=`Scenario ${result.queued?'command sent':'applied'}: ${result.scenario.replaceAll('_',' ')}. The sensor will gradually adapt.`;
      await refresh();
    }catch(err){notice.className='error';notice.textContent=err.message;}
    finally{btn.disabled=false;btn.style.opacity='1';}
  });
  refresh();setInterval(refresh,2000);setInterval(updateConnection,3000);
  setInterval(()=>{
    const last = document.getElementById('last-updated');
    if (last && rows.length) last.textContent=relativeTime(rows[rows.length-1].recorded_at);
  },1000);
}
document.addEventListener('DOMContentLoaded',initialize);
