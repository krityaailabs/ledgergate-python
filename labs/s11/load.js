// Lab s11 (lecture 11.5): a load test of LedgerGate behind the gateway. Same file in both repos.
// It runs inside the gateway's network namespace (the k6 service in compose.gateway.yaml), so it calls the
// gateway at http://localhost:8080 exactly as a client on your machine would, without a port forward in between.
//
//   RATE      tool calls a second, arriving on a timetable (open model); default 20
//   SECONDS   how long the measured part lasts; default 30 (after a 10-second warm-up that is not measured)
//   TOKEN_ADA, TOKEN_BRAM, TOKEN_CHEN, TOKEN_DARA   access tokens, fetched just before the run
//
// The mix is fixed and the same every run: of every 10 calls, 1 tools/list, 2 list_accounts, 2 get_account,
// 3 list_transactions, 2 get_branch_hours. No payments: they would move balances and meet the payment limit.
// The pass mark is in `thresholds`: p95 under 250 ms, p99 under 500 ms, fewer than 1% failed calls.
import http from 'k6/http';
import { check } from 'k6';
import { Counter } from 'k6/metrics';
import exec from 'k6/execution';

const RATE = Number(__ENV.RATE || 20);
const SECONDS = Number(__ENV.SECONDS || 30);
const USERS = [
  { name: 'ada', customer: 'C-1001', account: 'A-2001' },
  { name: 'bram', customer: 'C-1002', account: 'A-2003' },
  { name: 'chen', customer: 'C-1003', account: 'A-2004' },
  { name: 'dara', customer: 'C-1004', account: 'A-2006' },
].map((u) => ({ ...u, token: __ENV[`TOKEN_${u.name.toUpperCase()}`] }));

const MIX = ['tools/list', 'list_accounts', 'list_accounts', 'get_account', 'get_account',
  'list_transactions', 'list_transactions', 'list_transactions', 'get_branch_hours', 'get_branch_hours'];

const gatewayStore = new Counter('answered_by_gateway_store');
const limited = new Counter('refused_by_rate_limit');

const arrivals = (start, tags) => ({
  executor: 'constant-arrival-rate', exec: 'call', rate: RATE, timeUnit: '1s',
  preAllocatedVUs: 50, maxVUs: 400, startTime: start, tags,
});

export const options = {
  scenarios: {
    warmup: { ...arrivals('0s', { phase: 'warmup' }), duration: '10s' },
    measure: { ...arrivals('10s', { phase: 'measure' }), duration: `${SECONDS}s` },
  },
  thresholds: {
    'http_req_duration{phase:measure}': ['p(95)<250', 'p(99)<500'],
    'http_req_failed{phase:measure}': ['rate<0.01'],
    'checks{phase:measure}': ['rate>0.99'],
    // Listed so that the summary shows them for the measured part; they never fail the run.
    'http_reqs{phase:measure}': ['count>=0'],
    'answered_by_gateway_store{phase:measure}': ['count>=0'],
    'refused_by_rate_limit{phase:measure}': ['count>=0'],
  },
  summaryTrendStats: ['min', 'med', 'p(95)', 'p(99)', 'max'],
};

function request(method, name, args) {
  const params = { _meta: {
    'io.modelcontextprotocol/protocolVersion': '2026-07-28',
    'io.modelcontextprotocol/clientInfo': { name: 'ledgergate-load-test', version: '1.0.0' },
    'io.modelcontextprotocol/clientCapabilities': {},
  } };
  if (name) { params.name = name; params.arguments = args; }
  const headers = { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream',
    'MCP-Protocol-Version': '2026-07-28', 'Mcp-Method': method };
  if (name) headers['Mcp-Name'] = name;
  return { body: JSON.stringify({ jsonrpc: '2.0', id: exec.scenario.iterationInTest, method, params }), headers };
}

export function call() {
  const n = exec.scenario.iterationInTest;
  const user = USERS[n % USERS.length];
  const what = MIX[Math.floor(n / USERS.length) % MIX.length];
  let req;
  if (what === 'tools/list') req = request('tools/list');
  else if (what === 'list_accounts') req = request('tools/call', what, { customer_id: user.customer });
  else if (what === 'get_branch_hours') req = request('tools/call', what, { branch: 'LG-001' });
  else req = request('tools/call', what, { account_id: user.account });
  req.headers.Authorization = `Bearer ${user.token}`;
  const res = http.post('http://localhost:8080/mcp', req.body, { headers: req.headers, tags: { call: what } });
  if (res.headers['X-Gateway-Cache'] === 'hit') gatewayStore.add(1);
  if (res.status === 429) limited.add(1);
  check(res, {
    'answered with a result, not an error': (r) => {
      if (r.status !== 200) return false;
      const body = r.json();
      return body.result !== undefined && body.result.isError !== true;
    },
  });
}
