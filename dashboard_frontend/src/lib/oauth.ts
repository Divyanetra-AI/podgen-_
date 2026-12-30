/**
 * Open a platform's sign-in window. `onDone` runs once, when the window
 * reports back or is closed. Closing without a report still counts: when the
 * callback page lives on another host its message can't reach this one, but the
 * connection may well have been saved, so the caller should re-check.
 */
export function openOAuthPopup(url: string, onDone: () => void, onFail: (msg: string) => void) {
  const w = 600;
  const h = 700;
  const left = Math.max(0, (screen.width - w) / 2);
  const top = Math.max(0, (screen.height - h) / 2);
  const popup = window.open(
    url,
    'oauth_popup',
    `width=${w},height=${h},left=${left},top=${top},toolbar=no,menubar=no,scrollbars=yes`
  );
  if (!popup || popup.closed) {
    onFail('Your browser blocked the sign-in window. Allow pop-ups for this site, then try again.');
    return;
  }
  let finished = false;
  const finish = (error?: string) => {
    if (finished) return;
    finished = true;
    window.removeEventListener('message', onMsg);
    clearInterval(poll);
    if (error) onFail(error);
    else onDone();
  };
  const onMsg = (ev: MessageEvent) => {
    if (ev.origin !== window.location.origin || !['LINKEDIN_AUTH', 'ZERNIO_LINKEDIN_CONNECTED'].includes(ev.data?.type)) return;
    finish(ev.data.success === false ? ev.data.message || 'Connection failed.' : undefined);
  };
  window.addEventListener('message', onMsg);
  const poll = window.setInterval(() => {
    if (popup.closed) finish();
  }, 600);
}
