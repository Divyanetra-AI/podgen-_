import { useEffect, useState } from 'react';

const PREFIX = '#dash/';
const DEFAULT_SECTION = 'overview';

function readSection(): string {
  const hash = window.location.hash;
  if (!hash.startsWith(PREFIX)) return DEFAULT_SECTION;
  return hash.slice(PREFIX.length) || DEFAULT_SECTION;
}

const depth = (): number => window.history.state?.depth ?? 0;

// Namespaced hash router scoped to the dashboard (#dash/<section>) — never
// hits the server (main.py has no SPA-fallback route), so refresh/deep-link
// works for free as long as openApp()'s gating chain lands on the dashboard.
export function useHashRoute(): [section: string, navigate: (section: string) => void, back: () => void] {
  const [section, setSection] = useState(readSection);

  useEffect(() => {
    const onHashChange = () => setSection(readSection());
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const navigate = (next: string) => {
    if (next === section) return;
    // How many dashboard pages are behind this one. Kept on the history entry
    // so it stays right after a reload or the browser's own Back button.
    window.history.pushState({ depth: depth() + 1 }, '', PREFIX + next);
    setSection(next);
  };

  // Never leaves the dashboard: with no earlier page, it goes to Home.
  const back = () => (depth() > 0 ? window.history.back() : navigate(DEFAULT_SECTION));

  return [section, navigate, back];
}
