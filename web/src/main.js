import { getConfig, startAttempt } from './api.js';
import { Telemetry } from './telemetry.js';
import { Exam } from './exam.js';
import { Panel } from './panel.js';

const app = document.getElementById('app');

async function home() {
  const cfg = await getConfig();
  app.innerHTML = `
    <main class="home">
      <h1>Student Mindmap</h1>
      <p class="sub">${cfg.name}: ${cfg.questions.length} questions, ${cfg.duration_min} minutes. Every click becomes a telemetry event you can watch.</p>
      <label>Your name <input id="name" value="Reviewer" maxlength="40"></label>
      <button id="go" class="primary">Start the test</button>
    </main>`;
  document.getElementById('go').onclick = async () => {
    const name = document.getElementById('name').value;
    const s = await startAttempt(name);
    run(s);
  };
}

function run(s) {
  const tel = new Telemetry({ attempt_id: s.attempt_id, tenant_id: s.tenant_id, test_id: s.test_id, intervalS: s.config.chunk_interval_s });
  app.innerHTML = '<div id="exam"></div><div id="panel"></div>';
  new Panel(document.getElementById('panel'), tel);
  const exam = new Exam(document.getElementById('exam'), s.config, tel);
  window.__mindmap = { tel, exam, session: s };        // handy for the console and for tests
  exam.start();
}

home();
