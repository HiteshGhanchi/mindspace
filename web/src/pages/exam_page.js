import { getConfig } from '../api.js';
import { Telemetry } from '../telemetry.js';
import { Exam } from '../exam.js';
import { Panel } from '../panel.js';

export function examPage(app, ctx) {
  const s = ctx.state.session;
  if (!s) { ctx.go('#/home'); return; }
  app.innerHTML = '<div id="exam"></div><div id="panel"></div>';
  const tel = ctx.state.tel = new Telemetry({ attempt_id: s.attempt_id, tenant_id: s.tenant_id, test_id: s.test_id, intervalS: s.config.chunk_interval_s });
  const panel = new Panel(document.getElementById('panel'), tel);
  const exam = new Exam(document.getElementById('exam'), s.config, tel, s.plan, async () => {
    await tel.flush('submit');
    ctx.go(`#/photos/${s.attempt_id}`);
  });
  window.__mindmap = { tel, exam, session: s };
  exam.start();
  ctx.set(() => { panel.stop?.(); document.body.classList.remove('has-panel'); });
  document.body.classList.add('has-panel');
}
