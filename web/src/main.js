import { getCode, setCode, auth } from './api.js';
import { esc } from './util.js';
import { gate, home, explore } from './pages/home.js';
import { examPage } from './pages/exam_page.js';
import { photosPage } from './pages/photos.js';
import { progressPage } from './pages/progress.js';
import { feedbackPage, cardPage } from './pages/feedback.js';
import { profilePage } from './pages/profile.js';
import { strategyPage } from './pages/strategy.js';
import { howPage } from './pages/how.js';

export const state = { session: null, tel: null };       // the reviewer's own attempt
const app = document.getElementById('app');
let cleanup = null;
let token = 0;

function shell(inner, page, mine_token) {
  if (mine_token !== undefined && mine_token !== token) return document.createElement('main');   // a newer route took over
  const s = state.session;
  const mine = s ? `<li><a href="#/feedback/${s.attempt_id}" ${page === 'feedback' ? 'aria-current="page"' : ''}>My feedback</a></li><li><a href="#/plan/${s.student_id}/GT4" ${page === 'plan' ? 'aria-current="page"' : ''}>My next exam</a></li>` : '';
  app.innerHTML = `<header class="site"><div class="in"><a class="brand" href="#/home"><strong>Student Mindmap</strong></a>
    <nav aria-label="Pages"><ul><li><a href="#/home" ${page === 'home' ? 'aria-current="page"' : ''}>Home</a></li><li><a href="#/explore" ${page === 'explore' ? 'aria-current="page"' : ''}>Explore students</a></li>${mine}<li><a href="#/how" ${page === 'how' ? 'aria-current="page"' : ''}>How it works</a></li></ul></nav></div></header>
    <main id="main">${inner}</main>`;
  return document.getElementById('main');
}

async function route() {
  if (cleanup) { cleanup(); cleanup = null; }
  const [, name, a, b] = location.hash.split('/');
  if (!getCode() && name !== 'gate') { location.hash = '#/gate'; return; }
  const my = ++token;
  const ctx = { shell: (inner, page) => shell(inner, page, my), state, set: (fn) => (cleanup = fn), go: (h) => (location.hash = h) };
  try {
    switch (name) {
      case 'gate': return gate(app, ctx);
      case 'explore': return explore(ctx);
      case 'exam': return examPage(app, ctx);
      case 'photos': return photosPage(ctx, a);
      case 'progress': return progressPage(ctx, a);
      case 'feedback': return feedbackPage(ctx, a);
      case 'card': return cardPage(ctx, a, b);
      case 'profile': return profilePage(ctx, a);
      case 'plan': return strategyPage(ctx, a, b || 'GT4');
      case 'how': return howPage(ctx);
      default: return home(ctx);
    }
  } catch (e) {
    shell(`<div class="box"><h1>Something went wrong</h1><p class="muted">${esc(e.message)}</p><p><a href="#/home">Back home</a></p></div>`, '');
  }
}
window.addEventListener('hashchange', route);
route();
