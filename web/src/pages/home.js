import { auth, setCode, getCode, students, getConfig, startAttempt } from '../api.js';
import { esc } from '../util.js';

export function gate(app, ctx) {
  app.innerHTML = `<main class="home"><h1>Student Mindmap</h1>
    <p class="sub">A prototype that turns exam telemetry and rough-work photos into feedback and a plan for the next test. Enter the demo access code to continue.</p>
    <form id="f"><label>Access code <input id="code" type="password" autocomplete="off" required></label>
    <button class="primary">Continue</button><p id="err" class="bad" role="alert"></p></form></main>`;
  document.getElementById('f').onsubmit = async (e) => {
    e.preventDefault();
    const code = document.getElementById('code').value;
    try { setCode(code); await auth(code); location.hash = '#/home'; }
    catch { setCode(''); document.getElementById('err').textContent = 'That code was not accepted.'; }
  };
}

export async function home(ctx) {
  const cfg = await getConfig();
  const m = ctx.shell(`<h1>Welcome</h1><p class="sub">Two ways in. Everything you do is recorded as telemetry and you can watch it happen.</p>
    <div class="grid2">
      <section class="box"><h2>Take a test as a new student</h2>
        <p>${esc(cfg.name)}: ${cfg.questions.length} questions (2 per section), ${cfg.duration_min} minutes. Then upload photos of your rough work, run the analysis and read your feedback and your plan for the next exam.</p>
        <label>Your name <input id="name" value="Reviewer" maxlength="40"></label>
        <label class="inline"><input type="checkbox" id="coach"> Show the in-exam coaching demo (uses a sample plan)</label>
        <button id="go" class="primary">Start the test</button></section>
      <section class="box"><h2>Explore an existing student</h2>
        <p>Three simulated students (Aarav, Diya, Kabir) with Grand Tests 1 to 3 and a homework already analysed: feedback per test, the profile timeline, and the plan for GT4.</p>
        <a class="btn primary" href="#/explore">Explore students</a></section>
    </div><p><a href="#/how">How it works: token ledger, the exact prompts, tokens vs tests</a></p>`, 'home');
  m.querySelector('#go').onclick = async () => {
    ctx.state.session = await startAttempt(m.querySelector('#name').value, m.querySelector('#coach').checked);
    ctx.state.tel = null;
    ctx.go('#/exam');
  };
}

export async function explore(ctx) {
  const d = await students();
  ctx.shell(`<h1>Existing students</h1><p class="sub">Simulated students; their history was processed by the same pipeline.</p><div class="grid2">${d.students.map((s) => `
    <section class="box"><h2>${esc(s.name)} <span class="muted">(${s.student_id})</span></h2><p class="muted">${esc(s.persona)}</p>
      <p><strong>Feedback by test</strong></p><ul class="plain">${s.attempts.map((a) => `<li><a href="#/feedback/${a.attempt_id}">${esc(a.test)}</a></li>`).join('')}</ul>
      <p><a href="#/profile/${s.student_id}">Profile timeline</a> · ${s.strategies.filter((t) => t === 'GT4').map((t) => `<a href="#/plan/${s.student_id}/${t}">Next exam plan (${t})</a>`).join('')}</p></section>`).join('')}</div>`, 'explore');
}
