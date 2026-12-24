import { driveContext } from './site-drive-context.js?v=1';
const mount = document.getElementById('ia-root');
function start() {
  if (mount && window.PhnxAI && !mount.hasChildNodes()) window.PhnxAI.openConversation({ ...driveContext, mount });
}
if (!['#sources', '#rag'].includes(location.hash)) start();
document.getElementById('kb-chat').addEventListener('click', start);
window.addEventListener('hashchange', () => { if (!['#sources','#rag'].includes(location.hash)) start(); });
