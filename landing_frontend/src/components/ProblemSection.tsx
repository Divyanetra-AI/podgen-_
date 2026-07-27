import React, { useEffect, useRef, useState } from 'react';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import { Zap, Globe, Cpu, MessageSquare, Share2 } from 'lucide-react';

gsap.registerPlugin(ScrollTrigger);

interface WorkflowStep {
  badge: string;
  time: string;
  title: string;
  desc: string;
  icon: React.ComponentType<{ className?: string }>;
}

const STEPS: WorkflowStep[] = [
  {
    badge: 'STEP 01',
    time: 'One-time setup',
    title: 'Brand & URL Ingestion',
    desc: 'Reads your domain, blog, and social accounts to lock in brand voice and target keywords.',
    icon: Globe,
  },
  {
    badge: 'STEP 02',
    time: '8:00 AM daily',
    title: 'Gemini 2.5 Drafts the Brief',
    desc: 'Generates a grounded 1,400-word article, a 3-minute audio script, and carousel slides.',
    icon: Cpu,
  },
  {
    badge: 'STEP 03',
    time: '2-second reply',
    title: 'WhatsApp 1-Click Approval',
    desc: 'The brief arrives on your phone. Reply "APPROVE" to publish, or send edits as a voice note.',
    icon: MessageSquare,
  },
  {
    badge: 'STEP 04',
    time: 'Under 2 seconds',
    title: 'Instant 4-Channel Fanout',
    desc: 'Published directly to your blog, podcast feed, LinkedIn, and X — automatically.',
    icon: Share2,
  },
];

const METRICS = [
  { label: 'Weekly time spent', before: '15+ hrs', after: '10 mins' },
  { label: 'Average cost / brief', before: '$400', after: '$12' },
  { label: 'Publishing cadence', before: '1 post/wk', after: '5 posts/wk' },
  { label: 'Dashboards needed', before: '5+ apps', after: '0 (WhatsApp)' },
];

export const ProblemSection: React.FC = () => {
  const sectionRef = useRef<HTMLElement>(null);
  const leftRef = useRef<HTMLDivElement>(null);
  const stepRefs = useRef<Array<HTMLDivElement | null>>([]);
  const [active, setActive] = useState(0);
  const activeRef = useRef(0);

  useEffect(() => {
    const ctx = gsap.context(() => {
      const mm = gsap.matchMedia();

      mm.add('(min-width: 1024px)', () => {
        ScrollTrigger.create({
          trigger: sectionRef.current,
          start: 'top top',
          end: 'bottom bottom',
          pin: leftRef.current,
        });
      });

      ScrollTrigger.create({
        trigger: sectionRef.current,
        start: 'top top',
        end: 'bottom bottom',
        scrub: 0.3,
        onUpdate: (self) => {
          const idx = Math.min(STEPS.length - 1, Math.floor(self.progress * STEPS.length));
          if (idx !== activeRef.current) {
            activeRef.current = idx;
            setActive(idx);
          }
        },
      });

      stepRefs.current.forEach((el) => {
        if (!el) return;
        gsap.fromTo(
          el,
          { opacity: 0.18, y: 56, scale: 0.96 },
          {
            opacity: 1,
            y: 0,
            scale: 1,
            ease: 'none',
            scrollTrigger: {
              trigger: el,
              start: 'top 82%',
              end: 'top 38%',
              scrub: 0.4,
            },
          }
        );
      });
    }, sectionRef);

    // landing.css is loaded behind an async gate (see static/index.html —
    // it only becomes active once auth resolves and the landing screen is
    // actually shown), and this React app mounts eagerly regardless of
    // which screen is currently visible. If this effect runs before that
    // stylesheet's rules are applied, GSAP measures every box at 0x0 and
    // bakes that into the pin/spacer — refresh once the CSS is confirmed
    // live to force a correct re-measure.
    let stopped = false;
    const linkEl = document.getElementById('landing-css') as HTMLLinkElement | null;
    const tryRefresh = () => {
      if (stopped) return;
      if (linkEl && linkEl.media === 'all') {
        ScrollTrigger.refresh();
      } else {
        requestAnimationFrame(tryRefresh);
      }
    };
    requestAnimationFrame(tryRefresh);

    return () => {
      stopped = true;
      ctx.revert();
    };
  }, []);

  return (
    <section
      id="problem"
      ref={sectionRef}
      className="relative bg-white text-slate-900 border-b border-slate-200 overflow-hidden"
    >
      <div className="absolute inset-0 bg-[linear-gradient(to_right,#00000008_1px,transparent_1px),linear-gradient(to_bottom,#00000008_1px,transparent_1px)] bg-[size:3rem_3rem] pointer-events-none" />

      <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10 flex flex-col lg:flex-row lg:justify-between lg:gap-x-16 xl:gap-x-20">
        {/* LEFT — pinned narrative card */}
        <div ref={leftRef} className="lg:w-[440px] xl:w-[460px] shrink-0 py-16 lg:py-0 lg:h-screen flex items-center">
          <div className="relative w-full rounded-[28px] border border-slate-200 bg-gradient-to-br from-[#FAFAF8] to-white p-8 sm:p-10 shadow-[0_8px_40px_-12px_rgba(15,23,42,0.12)] overflow-hidden">
            <div className="absolute -top-20 -right-20 w-56 h-56 bg-emerald-200/40 rounded-full blur-3xl pointer-events-none" />
            <div className="absolute -bottom-24 -left-16 w-48 h-48 bg-teal-200/30 rounded-full blur-3xl pointer-events-none" />

            <div className="relative">
              <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-emerald-50 border border-emerald-300 text-emerald-800 text-xs font-mono font-bold uppercase tracking-wider mb-5 shadow-sm w-fit">
                <Zap className="w-3.5 h-3.5 text-emerald-600" />
                <span>How It Works</span>
              </div>
              <h2 className="text-4xl sm:text-5xl font-black tracking-tight text-slate-900 leading-[1.08]">
                How Autonomous Content Ops{' '}
                <span className="text-transparent bg-clip-text bg-gradient-to-r from-emerald-600 via-teal-600 to-emerald-800">
                  Replaces the 15-Hour Manual Grind
                </span>
              </h2>
              <p className="mt-5 text-base sm:text-lg text-slate-600">
                From a domain URL to a published, multi-channel release — four steps, once a day.
              </p>

              <div className="mt-8 grid grid-cols-2 gap-3 font-mono">
                {METRICS.map((m) => (
                  <div key={m.label} className="p-3.5 rounded-xl bg-white/80 border border-slate-200">
                    <span className="text-slate-400 text-[10px] uppercase font-bold block mb-1.5 leading-tight">
                      {m.label}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <span className="text-rose-500 line-through text-xs font-bold">{m.before}</span>
                      <span className="text-emerald-800 font-black text-sm">{m.after}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>

        {/* RIGHT — self-contained step cards revealed on scroll */}
        <div className="w-full lg:max-w-[520px] xl:max-w-[560px] py-16 lg:py-24">
          <div className="space-y-8 sm:space-y-10">
            {STEPS.map((step, i) => {
              const Icon = step.icon;
              const isActive = active === i;
              return (
                <div
                  key={step.badge}
                  ref={(el) => {
                    stepRefs.current[i] = el;
                  }}
                  className={`relative rounded-[28px] border-2 bg-white p-7 sm:p-8 overflow-hidden transition-all duration-300 ${
                    isActive
                      ? 'border-emerald-400 shadow-[0_16px_50px_-16px_rgba(5,150,105,0.35)]'
                      : 'border-slate-200 shadow-sm'
                  }`}
                >
                  <span
                    className={`pointer-events-none select-none absolute -top-4 right-5 text-[5.5rem] sm:text-[6.5rem] font-black leading-none transition-colors duration-300 ${
                      isActive ? 'text-emerald-50' : 'text-slate-50'
                    }`}
                  >
                    0{i + 1}
                  </span>
                  <div className="relative">
                    <div className="flex items-center gap-3 mb-5">
                      <div
                        className={`w-12 h-12 rounded-2xl border-2 flex items-center justify-center shrink-0 transition-colors duration-300 ${
                          isActive ? 'bg-emerald-50 border-emerald-500' : 'bg-slate-50 border-slate-200'
                        }`}
                      >
                        <Icon className={`w-5.5 h-5.5 transition-colors duration-300 ${isActive ? 'text-emerald-600' : 'text-slate-400'}`} />
                      </div>
                      <div className="flex items-center gap-2 text-[11px] font-mono font-bold text-emerald-700 tracking-wider uppercase">
                        <span>{step.badge}</span>
                        <span className="text-emerald-300">•</span>
                        <span className="text-slate-400 normal-case font-semibold">{step.time}</span>
                      </div>
                    </div>
                    <h3 className="text-xl sm:text-2xl font-black text-slate-900 mb-2">{step.title}</h3>
                    <p className="text-sm sm:text-base text-slate-600 leading-relaxed">{step.desc}</p>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </section>
  );
};
