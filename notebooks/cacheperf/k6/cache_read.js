// Tai mo (open model) cho GET /api/v1/diagrams/{id} voi cac kich ban cache cua DiagramIO (ADR-006):
//   Z = doc theo Zipf (s=1), U = doc ngau nhien deu, W = Zipf + 10% PUT (version lay tu chinh lan GET truoc).
// constant-arrival-rate => khong bi coordinated omission. Python (lib.measure_k6) ghi ctx.json (apis, token, ids, cum) roi goi:
//   k6 run -e CTX=ctx.json -e KIND=Z -e RATE=300 -e WARM=5 -e DUR=20 --summary-export out.json cache_read.js
// Nhieu instance: moi luot chon instance theo vong tron (round-robin) nhu client Python.
import http from 'k6/http';
import { Trend, Counter } from 'k6/metrics';

const ctx = JSON.parse(open(__ENV.CTX));
const KIND = __ENV.KIND;
const RATE = Number(__ENV.RATE);
const WARM = Number(__ENV.WARM || 0);
const DUR = Number(__ENV.DUR);
const MAX_VUS = Number(__ENV.MAX_VUS || 400);
const VUS = Math.min(Number(__ENV.VUS || 50), MAX_VUS);
const PUT_RATIO = Number(__ENV.PUT_RATIO || 0.1);

const reqMs = new Trend('req_ms', true);
const reqOk = new Counter('req_ok');
const reqErr = new Counter('req_errors');

const base = { executor: 'constant-arrival-rate', rate: RATE, timeUnit: '1s', preAllocatedVUs: VUS, maxVUs: MAX_VUS };
const scenarios = {};
if (WARM > 0) scenarios.warm = { ...base, duration: `${WARM}s`, exec: 'warm' };
scenarios.measure = { ...base, duration: `${DUR}s`, startTime: `${WARM}s`, exec: 'measure' };

export const options = {
  scenarios,
  discardResponseBodies: false,
  // sub-metric tach rieng so luot bi bo (server khong theo kip toc do) cua pha do
  thresholds: { 'dropped_iterations{scenario:measure}': ['count>=0'] },
};

const cum = ctx.cum;
const total = cum[cum.length - 1];
let rr = 0;

function pick() {
  if (KIND === 'U') return ctx.ids[Math.floor(Math.random() * ctx.ids.length)];
  const x = Math.random() * total;
  let lo = 0, hi = cum.length - 1;
  while (lo < hi) {            // tim hang dau tien co cum >= x (tim kiem nhi phan)
    const mid = (lo + hi) >> 1;
    if (cum[mid] >= x) hi = mid; else lo = mid + 1;
  }
  return ctx.ids[lo];
}

function once(record) {
  const api = ctx.apis[rr++ % ctx.apis.length];
  const id = pick();
  const h = { Authorization: `Bearer ${ctx.token}` };
  const r = http.get(`${api}/diagrams/${id}`, { headers: h, tags: { name: 'get' } });
  if (record) {
    if (r.status === 200) { reqOk.add(1); reqMs.add(r.timings.duration); } else { reqErr.add(1); }
  }
  if (KIND === 'W' && r.status === 200 && Math.random() < PUT_RATIO) {
    const d = r.json();
    const body = JSON.stringify({ title: d.title, diagramType: d.diagramType, version: d.version, data: d.data });
    http.put(`${api}/diagrams/${id}`, body, { headers: { ...h, 'Content-Type': 'application/json' }, tags: { name: 'put' } });
  }
}

export function warm() { once(false); }
export function measure() { once(true); }
