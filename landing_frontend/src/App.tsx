import React, { useEffect } from 'react';
import { Navbar } from './components/Navbar';
import { HeroSection } from './components/HeroSection';
import { ProblemSection } from './components/ProblemSection';
import { InteractiveMatrix } from './components/InteractiveMatrix';
import { OperationsLayer } from './components/OperationsLayer';
import { BrandIngestionDemo } from './components/BrandIngestionDemo';
import { SEOEditorialDesk } from './components/SEOEditorialDesk';
import { InstantAudioDesk } from './components/InstantAudioDesk';
import { SocialAdaptationDesk } from './components/SocialAdaptationDesk';
import { LiveWhatsappSimulator } from './components/LiveWhatsappSimulator';
import { SecuritySection } from './components/SecuritySection';
import { Footer } from './components/Footer';
import { initSmoothScroll, smoothScrollTo } from './lib/smoothScroll';

// static/index.html defines this globally (non-module <script>): openApp()
// routes to sign-in/setup/dashboard based on Clerk auth state.
declare global {
  interface Window {
    openApp?: () => void;
  }
}

const startApp = () => window.openApp?.();

export default function App() {
  useEffect(() => {
    initSmoothScroll();
  }, []);

  const scrollToSimulator = () => {
    smoothScrollTo('#simulator');
  };

  return (
    <div className="min-h-screen bg-[#0A0F0D] text-zinc-100 font-sans selection:bg-emerald-500 selection:text-[#0A0F0D] antialiased">
      {/* Navigation Header */}
      <Navbar onStartApp={startApp} />

      {/* Main Sections */}
      <main>
        <HeroSection
          onStartApp={startApp}
          onScrollToSimulator={scrollToSimulator}
        />
        <ProblemSection />
        <InteractiveMatrix />
        <OperationsLayer />
        <BrandIngestionDemo />
        <SEOEditorialDesk />
        <InstantAudioDesk />
        <SocialAdaptationDesk />
        <LiveWhatsappSimulator />
        <SecuritySection />
      </main>

      {/* Footer */}
      <Footer onStartApp={startApp} />
    </div>
  );
}
