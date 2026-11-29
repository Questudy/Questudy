import './styles.css';
import { renderHome } from './screens/home.ts';
import { renderMaps } from './screens/maps.ts';
import { renderCreate } from './screens/create.ts';
import { renderPlay } from './screens/play.ts';
import { applyPrefs, renderSettings } from './screens/settings.ts';

// 해시 주소: #/ 메인, #/maps 내 지도, #/create 지도 만들기, #/play/<지도ID> 탐험·전투, #/settings 설정
const app = document.getElementById('app')!;
let cleanup: (() => void) | void;

function route(): void {
  cleanup?.();
  document.querySelectorAll('.modal-backdrop').forEach((el) => el.remove());
  app.replaceChildren();
  const [, page, id] = (location.hash.replace(/^#/, '') || '/').split('/');
  window.scrollTo(0, 0);
  if (page === 'maps') cleanup = renderMaps(app);
  else if (page === 'create') cleanup = renderCreate(app);
  else if (page === 'settings') cleanup = renderSettings(app);
  else if (page === 'play' && id) cleanup = renderPlay(app, decodeURIComponent(id));
  else cleanup = renderHome(app);
}

applyPrefs();
window.addEventListener('hashchange', route);
route();
