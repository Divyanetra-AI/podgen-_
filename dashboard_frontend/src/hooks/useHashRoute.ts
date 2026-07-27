import { useEffect, useState } from 'react';

const PREFIX = '#dash/';
const DEFAULT_SECTION = 'overview';

function readSection(): string {
  const hash = window.location.hash;
  if (!hash.startsWith(PREFIX)) return DEFAULT_SECTION;
  return hash.slice(PREFIX.length) || DEFAULT_SECTION;
}

// Namespaced hash router scoped to the dashboard (#dash/<section>) — never
// hits the server (main.py has no SPA-fallback route), so refresh/deep-link
// works for free as long as openApp()'s gating chain lands on the dashboard.
export function useHashRoute(): [string, (section: string) => void] {
  const [section, setSection] = useState(readSection);

  useEffect(() => {
    const onHashChange = () => setSection(readSection());
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const navigate = (next: string) => {
    window.location.hash = PREFIX + next;
    setSection(next);
  };

  return [section, navigate];
}
