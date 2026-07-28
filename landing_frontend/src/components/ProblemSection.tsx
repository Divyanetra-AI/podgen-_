import React, { useEffect, useRef } from 'react';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import { Globe, Cpu, MessageSquare, Share2 } from 'lucide-react';

gsap.registerPlugin(ScrollTrigger);

const METRICS = [
  { before: '15+ hrs', after: '10 min', label: 'per week' },
  { before: '$400', after: '$12', label: 'per brief' },
  { before: '1 post', after: '5 posts', label: 'per week' },
  { before: '5+ apps', after: 'WhatsApp', label: 'to approve' },
];

const STEPS = [
  {
    n: '01',
    when: 'One-time',
    title: 'Ingest',
    desc: 'Reads your domain to lock in brand voice and target keywords.',
    icon: Globe,
  },
  {
    n: '02',
    when: '8:00 AM daily',
    title: 'Draft',
    desc: 'NetraSocial writes the article, the audio script, and the carousel.',
    icon: Cpu,
  },
  {
    n: '03',
    when: 'Two seconds',
    title: 'Approve',
    desc: 'The brief lands on your phone. Reply APPROVE — or send edits.',
    icon: MessageSquare,
  },
  {
    n: '04',
    when: 'Instant',
    title: 'Publish',
    desc: 'Fans out to your blog, podcast, LinkedIn, and X at once.',
    icon: Share2,
  },
];

export const ProblemSection: React.FC = () => {
  const sectionRef = useRef<HTMLElement>(null);

  useEffect(() => {
    const ctx = gsap.context(() => {
      // Nothing pins or scrubs — a mis-measure costs an animation, never the
      // layout. (An earlier version pinned a column and needed a stylesheet
      // timing workaround just to avoid a collapsed pin spacer.)
      gsap.utils.toArray<HTMLElement>('[data-reveal]').forEach((el, i) => {
        gsap.from(el, {
          opacity: 0,
          y: 26,
          duration: 0.5,
          ease: 'power2.out',
          delay: (i % 4) * 0.06,
          scrollTrigger: { trigger: el, start: 'top 88%', once: true },
        });
      });
    }, sectionRef);

    // landing.css loads behind an async gate (see static/index.html), and this
    // app mounts before that gate opens. Refresh once it's applied so triggers
    // sit at the right scroll offsets.
    let stopped = false;
    const linkEl = document.getElementById('landing-css') as HTMLLinkElement | null;
    const tryRefresh = () => {
      if (stopped) return;
      if (linkEl && linkEl.media === 'all') ScrollTrigger.refresh();
      else requestAnimationFrame(tryRefresh);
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

      <div className="relative z-10 max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-20 sm:py-28">
        {/* ── Header: rule + eyebrow, editorial rather than a badge pill ── */}
        <div className="max-w-3xl" data-reveal>
          <div className="flex items-center gap-3">
            <span className="h-px w-10 bg-emerald-600" />
            <span className="text-xs font-mono font-bold uppercase tracking-[0.22em] text-emerald-700">
              How it works
            </span>
          </div>
          <h2 className="mt-6 text-4xl sm:text-5xl lg:text-[3.75rem] font-black tracking-tight leading-[1.03]">
            Four steps. Once a day.
            <br />
            <span className="text-transparent bg-clip-text bg-gradient-to-r from-emerald-600 to-teal-600">
              Zero dashboards.
            </span>
          </h2>
          <p className="mt-6 text-lg text-slate-600 leading-relaxed max-w-xl">
            From your domain URL to a published, multi-channel release — approved with two
            replies on WhatsApp.
          </p>
        </div>

        {/* ── Inverted stat band. The page is white end-to-end, so flipping to
             near-black here is what actually stops the eye — and it lets the
             after-values carry real weight instead of sitting in yet another
             bordered box matching every other bordered box. ─────────────── */}
        <div
          className="relative mt-16 rounded-[28px] bg-slate-950 overflow-hidden shadow-[0_30px_80px_-30px_rgba(2,6,23,0.6)]"
          data-reveal
        >
          <div className="absolute inset-0 bg-[linear-gradient(to_right,#ffffff0a_1px,transparent_1px),linear-gradient(to_bottom,#ffffff0a_1px,transparent_1px)] bg-[size:2.5rem_2.5rem]" />
          <div className="absolute -top-32 -right-24 w-80 h-80 rounded-full bg-emerald-500/20 blur-3xl" />
          <div className="absolute -bottom-32 -left-24 w-72 h-72 rounded-full bg-teal-500/10 blur-3xl" />

          <div className="relative px-7 sm:px-10 pt-8 pb-9">
            <div className="flex items-center gap-2.5 mb-8">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
              <span className="text-[11px] font-mono font-bold uppercase tracking-[0.2em] text-emerald-400">
                Manual content ops → NetraSocial
              </span>
            </div>

            <div className="grid grid-cols-2 lg:grid-cols-4 gap-y-9 gap-x-4">
              {METRICS.map((m, i) => (
                <div
                  key={m.after + m.label}
                  className={`lg:px-7 ${i > 0 ? 'lg:border-l lg:border-white/10' : 'lg:pl-0'} ${
                    i === METRICS.length - 1 ? 'lg:pr-0' : ''
                  }`}
                >
                  <div className="font-mono text-sm text-slate-500 line-through decoration-rose-500/70 decoration-2">
                    {m.before}
                  </div>
                  {/* Scales down on small screens: at 2 columns on a 420px
                      viewport a half-column is ~150px, and the longest value
                      ("WhatsApp") ran past the panel's padding at text-4xl. */}
                  <div className="mt-2 text-3xl sm:text-4xl lg:text-5xl font-black tracking-tight text-white leading-none">
                    {m.after}
                  </div>
                  <div className="mt-2.5 text-[11px] font-semibold uppercase tracking-[0.15em] text-emerald-400/90">
                    {m.label}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* ── Pipeline rail. Borderless: the connecting line does the grouping
             that four card outlines were doing, and it reads as a sequence
             rather than four unrelated tiles. ──────────────────────────── */}
        <div className="relative mt-20">
          {/* the rail itself — desktop only; nodes sit on top of it */}
          <div className="hidden lg:block absolute left-0 right-0 top-7 h-px bg-gradient-to-r from-transparent via-slate-300 to-transparent" />

          <div className="grid gap-10 lg:grid-cols-4 lg:gap-8">
            {STEPS.map((s) => {
              const Icon = s.icon;
              return (
                <div key={s.n} className="group relative" data-reveal>
                  <div className="flex items-center gap-4 lg:block">
                    <div className="relative shrink-0 w-14 h-14 rounded-2xl bg-white border border-slate-200 flex items-center justify-center shadow-sm transition-all duration-300 group-hover:border-emerald-500 group-hover:shadow-[0_10px_30px_-10px_rgba(5,150,105,0.5)] group-hover:-translate-y-0.5">
                      <Icon className="w-6 h-6 text-emerald-600" />
                    </div>
                    <div className="lg:hidden font-mono text-sm font-bold text-slate-300">{s.n}</div>
                  </div>

                  <div className="mt-0 lg:mt-7">
                    <div className="hidden lg:flex items-baseline gap-2.5">
                      <span className="font-mono text-sm font-bold text-slate-300">{s.n}</span>
                      <span className="h-px flex-1 bg-slate-200" />
                    </div>

                    <h3 className="mt-0 lg:mt-4 text-2xl font-black tracking-tight">{s.title}</h3>
                    <p className="mt-2.5 text-[15px] text-slate-600 leading-relaxed">{s.desc}</p>
                    <span className="mt-4 inline-block text-[11px] font-mono font-bold uppercase tracking-[0.15em] text-emerald-700">
                      {s.when}
                    </span>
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
