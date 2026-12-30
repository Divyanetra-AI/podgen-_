import React, { useCallback, useEffect, useState } from 'react';
import { ArrowLeft, Menu } from 'lucide-react';
import { Sidebar } from './components/Sidebar';
import { useHashRoute } from './hooks/useHashRoute';
import { getBusinessProfile } from './api';
import type { BusinessProfile } from './types';
import { SkeletonRows, Button, Toaster } from './components/ui';
import { completeProfile } from './lib/profile';
import { clearCache, openCache } from './lib/resource';
import { prefetchAll } from './lib/data';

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
import { ConnectWebsite } from './components/sections/ConnectWebsite';
import { ConnectSocials } from './components/sections/ConnectSocials';
import { AdCampaigns } from './components/sections/AdCampaigns';
import { Reviews } from './components/sections/Reviews';
import { WhatsAppFlow } from './components/sections/WhatsAppFlow';
import { Settings } from './components/sections/Settings';
import { Admin } from './components/sections/Admin';

export default function App() {
  const [section, navigate, back] = useHashRoute();
  const [profile, setProfile] = useState<BusinessProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [retryTick, setRetryTick] = useState(0);
  const [navOpen, setNavOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const open = (p: BusinessProfile) => {
      const full = completeProfile(p);
      // clerk_user_id is on every response, so saved data can never be shown
      // to whoever signs in next on this browser.
      openCache(full.clerk_user_id);
      setProfile(full);
      setLoading(false);
      prefetchAll(!!window.S?.isAdmin);
    };
    const load = () => {
      setLoadError(false);
      // index.html has just fetched this to decide which screen to show.
      const known = window.S?.businessProfile;
      if (known?.clerk_user_id) return open(known);
      setLoading(true);
      getBusinessProfile()
        .then((p) => {
          if (cancelled) return;
          if (window.S) window.S.businessProfile = p;
          open(p);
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
    clearCache();
    window.doLogout?.();
  };

  // Saving returns the saved fields, so nothing has to be fetched again.
  const updateProfile = useCallback((fields: Partial<BusinessProfile>) => {
    setProfile((p) => {
      const next = completeProfile({ ...p, ...fields });
      if (window.S) window.S.businessProfile = next;
      return next;
    });
  }, []);

  let content: React.ReactNode;
  if (loading) {
    content = <SkeletonRows rows={3} className="h-40" />;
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
    const home = <Overview profile={profile} isAdmin={isAdmin} onNavigate={navigate} />;
    switch (section) {
      case 'blog':
        content = <Blog profile={profile} onNavigate={navigate} />;
        break;
      case 'podcast':
        content = <Podcast profile={profile} onNavigate={navigate} />;
        break;
      case 'library':
        content = <ContentLibrary onNavigate={navigate} />;
        break;
      case 'website':
        content = <ConnectWebsite profile={profile} onProfile={updateProfile} onNavigate={navigate} />;
        break;
      case 'socials':
        content = <ConnectSocials />;
        break;
      case 'ads':
        content = <AdCampaigns profile={profile} onProfile={updateProfile} />;
        break;
      case 'reviews':
        content = <Reviews />;
        break;
      case 'whatsapp':
        content = <WhatsAppFlow profile={profile} onProfile={updateProfile} isAdmin={isAdmin} />;
        break;
      case 'settings':
        content = <Settings profile={profile} onProfile={updateProfile} />;
        break;
      case 'admin':
        content = isAdmin ? <Admin /> : home;
        break;
      default:
        content = home;
    }
  }

  return (
    <div className="flex h-screen w-full bg-[#FAFAF8] text-slate-900 font-sans antialiased">
      <Sidebar
        active={section}
        onNavigate={(id) => {
          navigate(id);
          setNavOpen(false); // a drawer that stays open over the page it just navigated to is worse than no drawer
        }}
        isAdmin={isAdmin}
        siteName={siteName}
        userName={userName}
        onLogout={handleLogout}
        open={navOpen}
      />

      {/* Backdrop — only while the drawer is open, and only below lg. */}
      {navOpen && (
        <div
          className="fixed inset-0 z-30 bg-slate-900/40 lg:hidden"
          onClick={() => setNavOpen(false)}
          aria-hidden="true"
        />
      )}

      <div className="flex-1 flex flex-col min-w-0">
        {/* Mobile top bar. The sidebar is off-canvas below lg, so without this
            there is no way to reach navigation on a phone at all. */}
        <header className="lg:hidden flex items-center gap-3 px-4 h-14 border-b border-slate-200 bg-white shrink-0">
          <button
            onClick={() => setNavOpen(true)}
            aria-label="Open navigation"
            className="p-2 -ml-2 rounded-lg text-slate-600 hover:bg-slate-100 cursor-pointer"
          >
            <Menu className="w-5 h-5" />
          </button>
          <button
            onClick={() => window.goSite?.()}
            aria-label="Go to the NetraSocial homepage"
            className="flex items-center gap-3 min-w-0 py-2 cursor-pointer"
          >
            <img
              src="/static/brand/netrasocial-mark.png"
              alt=""
              aria-hidden="true"
              className="h-5 w-auto object-contain shrink-0"
            />
            <span className="text-sm font-black tracking-tight truncate">{siteName || 'NetraSocial'}</span>
          </button>
        </header>

        <main key={section} className="flex-1 overflow-y-auto">
          {/* px-4 on phones — px-8 left almost no room once the viewport is 390px. */}
          <div className="max-w-6xl mx-auto px-4 sm:px-8 py-6 sm:py-8">
            <button
              onClick={() => (section === 'overview' ? window.goSite?.() : back())}
              className="inline-flex items-center gap-1.5 -ml-2 mb-3 px-2 py-1.5 rounded-lg text-sm font-semibold text-slate-500 hover:text-slate-900 hover:bg-slate-100 transition-colors cursor-pointer"
            >
              <ArrowLeft className="w-4 h-4" /> {section === 'overview' ? 'Back to website' : 'Back'}
            </button>
            {content}
          </div>
        </main>
      </div>
      <Toaster />
    </div>
  );
}
