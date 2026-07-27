import React, { useEffect, useState } from 'react';
import { Sidebar } from './components/Sidebar';
import { useHashRoute } from './hooks/useHashRoute';
import { getBusinessProfile } from './api';
import type { BusinessProfile } from './types';
import { Spinner, Button } from './components/ui';

// #dash-root exists in the DOM at all times (it's a permanent child of
// #dashScreen, just hidden via CSS until that screen is active), so this
// bundle mounts on every page load — including before real Clerk auth has
// resolved a token. Fetching immediately on mount races ahead of that:
// window.getToken() would return '' and /api/business/me would 401
// permanently (nothing ever retries it). static/index.html's enterDash()
// — only ever called once handleClerkAuth() has populated a real session —
// dispatches this event; we gate the first fetch on it instead of firing blind.
declare global {
  interface Window {
    __dashReady?: boolean;
  }
}

import { Overview } from './components/sections/Overview';
import { Blog } from './components/sections/Blog';
import { Podcast } from './components/sections/Podcast';
import { ContentLibrary } from './components/sections/ContentLibrary';
import { ConnectSocials } from './components/sections/ConnectSocials';
import { AdCampaigns } from './components/sections/AdCampaigns';
import { WhatsAppFlow } from './components/sections/WhatsAppFlow';
import { Settings } from './components/sections/Settings';
import { Admin } from './components/sections/Admin';

export default function App() {
  const [section, navigate] = useHashRoute();
  const [profile, setProfile] = useState<BusinessProfile | null>(window.S?.businessProfile ?? null);
  const [loading, setLoading] = useState(!profile);
  const [loadError, setLoadError] = useState(false);
  const [retryTick, setRetryTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const load = () => {
      setLoading(true);
      setLoadError(false);
      getBusinessProfile()
        .then((p) => {
          if (cancelled) return;
          setProfile(p);
          if (window.S) window.S.businessProfile = p;
        })
        .catch(() => !cancelled && setLoadError(true))
        .finally(() => !cancelled && setLoading(false));
    };

    if (window.__dashReady) {
      load();
      return () => {
        cancelled = true;
      };
    }
    const onReady = () => load();
    window.addEventListener('dash:ready', onReady, { once: true });
    return () => {
      cancelled = true;
      window.removeEventListener('dash:ready', onReady);
    };
  }, [retryTick]);

  const isAdmin = !!window.S?.isAdmin;
  // business_name first. window.S.site is whatever was typed into the legacy
  // Setup screen and cached in localStorage — usually a raw URL, which is why
  // the sidebar was showing a truncated "https://www.divyanet…". business_name
  // is the cleaned brand the onboarding form captured (_clean_brand_name
  // strips URLs out of it), so it's the one that's actually a name.
  const siteName = profile?.business_name || window.S?.site || '';
  const userName = window.S?.user || 'User';

  const handleLogout = () => {
    window.doLogout?.();
  };

  const refreshProfile = async () => {
    const p = await getBusinessProfile();
    setProfile(p);
    if (window.S) window.S.businessProfile = p;
  };

  let content: React.ReactNode;
  if (loading) {
    content = <Spinner label="Loading your dashboard…" />;
  } else if (!profile || loadError) {
    content = (
      <div className="flex flex-col items-center gap-3 py-16">
        <p className="text-sm text-slate-500">Could not load your business profile.</p>
        <Button variant="secondary" onClick={() => setRetryTick((t) => t + 1)}>
          Retry
        </Button>
      </div>
    );
  } else {
    switch (section) {
      case 'blog':
        content = <Blog profile={profile} />;
        break;
      case 'podcast':
        content = <Podcast profile={profile} />;
        break;
      case 'library':
        content = <ContentLibrary />;
        break;
      case 'socials':
        content = <ConnectSocials />;
        break;
      case 'ads':
        content = <AdCampaigns profile={profile} />;
        break;
      case 'whatsapp':
        content = <WhatsAppFlow profile={profile} onProfileChange={refreshProfile} />;
        break;
      case 'settings':
        content = <Settings profile={profile} onProfileChange={refreshProfile} />;
        break;
      case 'admin':
        content = isAdmin ? <Admin /> : <Overview profile={profile} onNavigate={navigate} />;
        break;
      default:
        content = <Overview profile={profile} onNavigate={navigate} />;
    }
  }

  return (
    <div className="flex h-screen w-full bg-[#FAFAF8] text-slate-900 font-sans antialiased">
      <Sidebar
        active={section}
        onNavigate={navigate}
        isAdmin={isAdmin}
        siteName={siteName}
        userName={userName}
        onLogout={handleLogout}
      />
      <main className="flex-1 overflow-y-auto">
        <div className="max-w-5xl mx-auto px-8 py-8">{content}</div>
      </main>
    </div>
  );
}
