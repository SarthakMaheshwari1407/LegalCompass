// k6 load test for the two search APIs, at one fixed request rate.
//
// Run through run_load.sh, which steps the rate up. Directly:
//   docker run --rm -i -e BASE_URL=http://host.docker.internal:3100 -e TARGET=search -e RATE=20 \
//     grafana/k6 run - < search_load.js
//
// TARGET=search   GET  /api/search?q=…                  (Postgres text search, no AI)
// TARGET=similar  POST /api/agent/similar-cases {query}  (embedding + vector/lexical search
//                                                         + model re-rank; run agent-service
//                                                         with AI_PROVIDER=fake and
//                                                         EMBEDDING_PROVIDER=hashing)
import http from "k6/http";
import { check } from "k6";

const BASE = __ENV.BASE_URL || "http://host.docker.internal:3100";
const TARGET = __ENV.TARGET || "search";
const RATE = Number(__ENV.RATE || 10);
const DURATION = __ENV.DURATION || "30s";

export const options = {
  scenarios: {
    fixed_rate: {
      executor: "constant-arrival-rate",
      rate: RATE,
      timeUnit: "1s",
      duration: DURATION,
      preAllocatedVUs: Math.max(10, RATE * 2),
      maxVUs: Math.max(50, RATE * 10),
    },
  },
  summaryTrendStats: ["avg", "med", "p(95)", "p(99)", "max"],
};

const TERMS = ["pension", "wages", "camp", "Haveri", "Lok Adalat", "ration card", "child marriage",
  "domestic violence", "bonded labour", "summons", "Aadhaar", "MGNREGA", "migrant", "fraud", "bail"];
const SITUATIONS = [
  "Widows in our district stopped receiving pensions after records were digitised",
  "Brick kiln workers were not paid their wages at the end of the season",
  "Villagers keep missing court dates because summons are in another language",
  "Families lost ration cards in a database clean-up and need them restored",
  "Women at our camps are afraid to report domestic violence in front of relatives",
  "Undertrial prisoners cannot afford lawyers and stay in jail for months",
];

export function setup() {
  const res = http.post(`${BASE}/api/auth/login`,
    JSON.stringify({ email: "reader@seed.outlawedotr.local", password: "ChangeMe123!seed", mode: "reader" }),
    { headers: { "Content-Type": "application/json" } });
  const cookies = Object.entries(res.cookies).map(([name, values]) => `${name}=${values[0].value}`).join("; ");
  if (!cookies) throw new Error(`login failed: ${res.status}`);
  return { cookie: cookies };
}

export default function (data) {
  const headers = { Cookie: data.cookie, "Content-Type": "application/json" };
  let res;
  if (TARGET === "search") {
    const q = TERMS[Math.floor(Math.random() * TERMS.length)];
    res = http.get(`${BASE}/api/search?q=${encodeURIComponent(q)}`, { headers, tags: { name: "search" } });
  } else {
    const query = SITUATIONS[Math.floor(Math.random() * SITUATIONS.length)];
    res = http.post(`${BASE}/api/agent/similar-cases`, JSON.stringify({ query, match_count: 5 }),
      { headers, tags: { name: "similar" } });
  }
  check(res, { "status 200": (r) => r.status === 200 });
}
