import { how, API } from '../api.js';
import { esc, table } from '../util.js';

export async function howPage(ctx) {
  const d = await how(), p = d.proof, b = p?.budget;
  ctx.shell(`<h1>How it works</h1><p class="sub">Code computes every number; AI is used three times; no prompt carries raw events, past photos or transcripts.</p>
  <div class="cards"><div class="card"><div class="n">${d.model_calls}</div><div class="l">model calls made</div></div><div class="card"><div class="n">${d.cache_hits}</div><div class="l">served from cache (${d.hit_rate}%)</div></div>
  ${Object.entries(d.counts).map(([k, v]) => `<div class="card"><div class="n">${v.toLocaleString()}</div><div class="l">${esc(k)}</div></div>`).join('')}</div>
  <h2>Tokens vs tests taken (student s_1042)</h2>${d.chart ? `<img class="chart" src="${API}/chart.png" alt="Naive prompt grows from 21k to 189k tokens over 10 tests; the Mindmap prompt stays near 1.2k.">` : ''}
  ${p ? table('Naive dump vs Mindmap prompt (tests 1-4 real pipeline, 5-10 simulated)', ['Tests', 'Naive tokens', 'Mindmap tokens', 'Ratio'], p.series.map((r) => `<tr><th scope="row" class="num">${r.n_tests}</th><td class="num">${r.naive.toLocaleString()}</td><td class="num">${r.mindmap.toLocaleString()}</td><td class="num">${Math.round(r.naive / r.mindmap)}x</td></tr>`)) : ''}
  <h2>The exact prompts</h2>${d.prompts.map((x) => `<details><summary>${esc(x.name)}: ${x.tokens} tokens</summary><pre>${esc(x.text)}</pre></details>`).join('')}
  <h2>Token ledger</h2>${table('Every AI call by prompt type and model', ['Prompt', 'Model', 'Mode', 'Calls', 'Cache hits', 'Input', 'Output', 'USD'], d.ledger.map((r) => `<tr><th scope="row">${r.type}</th><td>${esc(r.model)}</td><td>${r.mode}</td><td class="num">${r.calls}</td><td class="num">${r.hits}</td><td class="num">${r.input.toLocaleString()}</td><td class="num">${r.output.toLocaleString()}</td><td class="num">${(+r.cost).toFixed(4)}</td></tr>`))}
  <h2>Cost per test</h2>${table('All AI calls attributed to each test', ['Test', 'Calls', 'Cache hits', 'Input', 'Output', 'USD'], d.per_test.map((r) => `<tr><th scope="row">${esc(r.test)}</th><td class="num">${r.calls}</td><td class="num">${r.hits}</td><td class="num">${r.input.toLocaleString()}</td><td class="num">${r.output.toLocaleString()}</td><td class="num">${(+r.cost).toFixed(4)}</td></tr>`))}
  ${b ? `<p><strong>About $${b.usd_5k_batch} in batch mode or $${b.usd_5k_live} live for a ${b.students.toLocaleString()}-student test</strong> (illustration from this prototype's ledger).</p>` : ''}
  <h2>Pipeline stages run</h2>${table('What the orchestrator ran', ['Test', 'Stage', 'Bundles', 'Rows', 'Seconds'], d.stages.map((s) => `<tr><th scope="row">${esc(s.test)}</th><td>${esc(s.stage)}</td><td class="num">${s.bundles}</td><td class="num">${s.rows}</td><td class="num">${(+s.seconds).toFixed(1)}</td></tr>`))}
  <p class="muted">Step Functions execution link: arrives with the cloud deployment.</p>`, 'how');
}
