import React, { useState, useEffect } from 'react';
import { motion } from 'motion/react';
import { MessageSquare, Sparkles, ArrowRight, Menu, X, CheckCircle2 } from 'lucide-react';
import { smoothScrollTo } from '../lib/smoothScroll';

interface NavbarProps {
  onStartApp: () => void;
}

export const Navbar: React.FC<NavbarProps> = ({ onStartApp }) => {
  const [scrolled, setScrolled] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  useEffect(() => {
    const handleScroll = () => {
      setScrolled(window.scrollY > 20);
    };
    window.addEventListener('scroll', handleScroll);
    return () => window.removeEventListener('scroll', handleScroll);
  }, []);

  const navLinks = [
    // Third target for this link: '#matrix' (4-Pillar index) and then '#seo'
    // (SEO Editorial Desk) have both been removed. '#operations' — "How
    // Operations Run Every Day" — is the remaining section that actually
    // describes what the product does, and unlike the per-pillar desks it
    // isn't tied to a single capability, so it should survive further edits.
    { label: 'Capabilities', href: '#operations' },
    { label: 'Live Sandbox', href: '#simulator' },
  ];

  return (
    <header
      className={`fixed top-0 left-0 right-0 z-50 transition-all duration-300 ${
        scrolled
          ? 'bg-white/90 backdrop-blur-md border-b border-emerald-900/10 py-3 shadow-md shadow-emerald-950/5'
          : 'bg-transparent py-5'
      }`}
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        {/* grid-cols-[1fr_auto_1fr] only from lg up — that's the first
            breakpoint where all three columns actually hold something. Below
            it, grid-template-columns still reserves a full 1fr track for the
            CTA column even while the CTA div is display:none (an empty
            explicit track still takes its fr-share of the free space; unlike
            an implicit 'auto' track, it does NOT collapse to zero just
            because nothing occupies it). At 390px that phantom column ate
            ~111px that should have gone to the logo, so "NetraSocial" was
            squeezed into a box narrower than the text — the span (nowrap)
            can't shrink, so it visibly overflowed its own container by
            ~19px, overlapping the Start/menu buttons. flex+justify-between
            below lg gives the two items that are actually visible there
            (logo, mobile-button-group) their natural width with nothing
            phantom to steal from either. */}
        <div className="flex items-center justify-between lg:grid lg:grid-cols-[1fr_auto_1fr] gap-4">
          {/* Brand Logo */}
          <a href="#" className="flex items-center gap-1.5 group justify-self-start">
            {/* netrasocial-mark.png is cropped to the artwork with no square
                padding, and sized by HEIGHT with width auto. The square
                asset (used for favicons) pads 500x410 artwork into a 560x560
                canvas, so at 40x40 the visible ink was only ~29px tall with
                dead space on every side — the mark read as a small object
                sitting apart from the wordmark rather than locked to it.
                Here the element box is the ink, so the gap in the markup is
                the gap you see. */}
            {/* Three different heights: hamburger button ~40px, Start button
                ~28px, this icon 16px — the icon was the odd one out, sized to
                pair with a 19px wordmark that isn't even shown below 380px.
                In icon-only mode (base, <380px) it now matches the Start/
                hamburger row height (h-9, 36px) so the three controls read as
                one set. From 380px, where the wordmark reappears, it steps
                back down to pair with the text at the tuned 1.15 mark:cap
                ratio — a lockup with text doesn't need to match button height
                the way a lone icon badge does. */}
            <img
              src="/static/brand/netrasocial-mark.png"
              alt=""
              aria-hidden="true"
              className="h-9 min-[380px]:h-5 sm:h-[26px] w-auto object-contain group-hover:scale-105 transition-transform duration-300"
            />
            {/* One line, set in the same display sans as every heading on the
                page. It was previously font-mono — a terminal face beside a
                glossy 3D mark — plus a version pill and a descriptor. The
                version told a buyer nothing (and disagreed with the footer's),
                and the descriptor repeated the hero sentence directly below
                it. What's left is the lockup doing one job. */}
            {/* 32px type -> 22.6px caps (this face renders caps at 0.705 of
                its size, measured). The mark sits at 26px, a 1.15 overshoot,
                because a bubble with a tail below the baseline has to exceed
                the caps to look level — the same reason a round letter
                overshoots a flat one.

                Down from 37px: against 15px nav links that was a 2.5x jump,
                which is what made the bar feel top-heavy rather than scaled.
                32/15 is close to a 2:1 step and the lockup keeps its internal
                proportion, so the name is still the largest thing here. */}
            {/* Scales down below sm. "NetraSocial" at 32px needs 229px, but
                the grid's first column is only 181px on a phone — the wordmark
                overflowed 16px into the column holding the Start button and
                sat underneath it. 24px keeps the same 1.15-ish mark-to-cap
                ratio and fits with room to spare. */}
            {/* Hidden under 380px rather than shrunk further. "NetraSocial"
                is 11 characters — chasing font-size down to fit sub-360px
                phones (many Android devices are 360px, some 320px) meant
                type too small to read comfortably. Logo-only below that
                width is a standard pattern and removes the overflow risk
                entirely instead of tuning against it. */}
            {/* 24px, up from 19px — the flex layout (fixed in the previous
                commit) gives this pairing 82-334px of clear space before the
                Start/menu buttons at every width from 380px up, so there was
                headroom to size it for better balance against the icon
                without reopening the overlap this component has twice shipped
                with. 20px icon / 24px text keeps the same ~1.15 mark:cap
                ratio used at every other size in this lockup. */}
            <span className="hidden min-[380px]:inline text-[24px] sm:text-[32px] font-black tracking-[-0.03em] text-slate-900 leading-none whitespace-nowrap">
              NetraSocial
            </span>
          </a>

          {/* Desktop Nav Links — the centred track */}
          <nav className="hidden md:flex items-center gap-8 justify-self-center">
            {navLinks.map((link) => (
              <a
                key={link.label}
                href={link.href}
                onClick={(e) => {
                  e.preventDefault();
                  smoothScrollTo(link.href);
                }}
                className="text-[15px] font-semibold text-slate-600 hover:text-emerald-700 transition-colors duration-200 relative group whitespace-nowrap"
              >
                {link.label}
                <span className="absolute -bottom-1 left-0 w-0 h-0.5 bg-emerald-600 transition-all duration-300 group-hover:w-full" />
              </a>
            ))}
          </nav>

          {/* CTA */}
          <div className="hidden lg:flex items-center justify-self-end">
            <button
              onClick={onStartApp}
              className="inline-flex items-center justify-center px-5 py-2.5 text-[15px] font-bold text-white rounded-xl bg-emerald-600 hover:bg-emerald-700 active:scale-98 transition-all shadow-lg shadow-emerald-600/20 gap-2 group cursor-pointer whitespace-nowrap"
            >
              <Sparkles className="w-4 h-4 text-emerald-200" />
              <span>Start Brief on WhatsApp</span>
              <ArrowRight className="w-4 h-4 group-hover:translate-x-0.5 transition-transform" />
            </button>
          </div>

          {/* Mobile menu button. Both controls set to an explicit h-9 (36px)
              rather than letting padding derive the height — that's what let
              them drift to two different sizes (Start ~28px via py-1.5 text-xs,
              hamburger ~40px via p-2 around a 24px icon) despite sitting in
              the same row. h-9 also matches the icon-only logo badge below
              380px, so the whole row reads as one set instead of three
              mismatched sizes. */}
          <div className="flex md:hidden items-center gap-2">
            <button
              onClick={onStartApp}
              className="h-9 px-4 inline-flex items-center justify-center rounded-lg bg-emerald-600 text-white font-bold text-sm cursor-pointer"
            >
              Start
            </button>
            <button
              onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
              className="h-9 w-9 inline-flex items-center justify-center rounded-lg text-slate-700 hover:text-slate-900 bg-slate-100 border border-slate-200 cursor-pointer"
            >
              {mobileMenuOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
            </button>
          </div>
        </div>

        {/* Mobile menu dropdown */}
        {mobileMenuOpen && (
          <motion.div
            initial={{ opacity: 0, y: -10 }}
            animate={{ opacity: 1, y: 0 }}
            className="md:hidden mt-4 p-5 rounded-2xl bg-white border border-slate-200 flex flex-col gap-3 shadow-2xl"
          >
            {navLinks.map((link) => (
              <a
                key={link.label}
                href={link.href}
                onClick={(e) => {
                  e.preventDefault();
                  setMobileMenuOpen(false);
                  smoothScrollTo(link.href);
                }}
                className="text-sm font-semibold text-slate-700 hover:text-emerald-700 py-1.5"
              >
                {link.label}
              </a>
            ))}
            <div className="pt-3 border-t border-slate-200 flex items-center justify-between">
              <span className="text-xs text-emerald-700 font-mono font-bold">100% Operational</span>
              <button
                onClick={() => {
                  setMobileMenuOpen(false);
                  onStartApp();
                }}
                className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold text-xs flex items-center gap-2"
              >
                Launch Brief
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </motion.div>
        )}
      </div>
    </header>
  );
};
