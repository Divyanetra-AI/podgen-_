import React from 'react';
import { motion } from 'motion/react';
import { Megaphone, ShieldCheck, SlidersHorizontal, CheckCircle2 } from 'lucide-react';

// The three lines each guardrail states are drawn directly from how the
// feature actually works (ads_agent_service.py's own module docstring calls
// this the "v1 safety model"): the agent only ever produces a *proposal* —
// launching a campaign happens exclusively through main.py's WhatsApp
// webhook, which re-checks the budget ceiling independently of whatever the
// agent proposed. Nothing here is aspirational copy.
const GUARDRAILS = [
  {
    icon: ShieldCheck,
    title: 'Never launches on its own',
    desc: 'The agent only ever drafts a proposal. A campaign goes live exclusively when you reply APPROVE AD.',
  },
  {
    icon: SlidersHorizontal,
    title: 'Budget ceiling, enforced twice',
    desc: 'Checked once when the proposal is drafted, and again — independently — at the moment of launch.',
  },
  {
    icon: CheckCircle2,
    title: 'One reply to adjust or launch',
    desc: 'SET BUDGET to change the number, APPROVE AD to launch, REJECT AD to skip. No ad manager to open.',
  },
];

// The conversation below is not invented copy — it mirrors the literal
// message strings the webhook sends (main.py's whatsapp_webhook handler and
// notify_publish_results' ad-proposal message).
const THREAD = [
  {
    from: 'netrasocial',
    text:
      '📈 Want to boost this as an ad?\n\nThe Serverless Migration piece is getting strong organic saves — a small paid push could extend it to your target audience.\n\nPlatform: Meta Ads\nBudget: ₹500/day, Aug 3 to Aug 10\n\nReply APPROVE AD to launch, SET BUDGET <amount> to adjust, or REJECT AD to skip.',
  },
  { from: 'you', text: 'SET BUDGET 300' },
  { from: 'netrasocial', text: 'Budget updated to ₹300/day. Reply APPROVE AD to launch.' },
  { from: 'you', text: 'APPROVE AD' },
  { from: 'netrasocial', text: '✅ Ad campaign launched on Meta Ads! Budget: ₹300/day.' },
];

export const AdsDesk: React.FC = () => {
  return (
    <section id="ads" className="py-24 bg-[#FAFAF8] text-slate-900 border-b border-slate-200 relative overflow-hidden">
      <div className="absolute inset-0 bg-[linear-gradient(to_right,#0000000a_1px,transparent_1px),linear-gradient(to_bottom,#0000000a_1px,transparent_1px)] bg-[size:4rem_4rem] pointer-events-none" />

      <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">
        {/* ── Header ─────────────────────────────────────────────── */}
        <div className="max-w-2xl mx-auto text-center mb-14">
          <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-white border border-emerald-200 text-emerald-800 text-[11px] font-mono font-bold uppercase tracking-[0.18em] mb-5 shadow-sm">
            <Megaphone className="w-3.5 h-3.5 text-emerald-600" />
            <span>Paid ads</span>
          </div>
          <h2 className="text-3xl sm:text-5xl font-black tracking-tight leading-[1.05]">
            Your content can run as a
            <span className="text-transparent bg-clip-text bg-gradient-to-r from-emerald-600 to-teal-600"> paid campaign</span>,
            too.
          </h2>
          <p className="mt-5 text-base sm:text-lg text-slate-600 leading-relaxed">
            After a post goes out, the agent can propose a Meta or LinkedIn ad campaign to extend its reach — capped
            to a budget you set, and launched only when you reply on WhatsApp.
          </p>
        </div>

        <div className="grid lg:grid-cols-2 gap-10 items-start">
          {/* ── Guardrails ───────────────────────────────────────── */}
          <div className="space-y-5">
            {GUARDRAILS.map((g, i) => {
              const Icon = g.icon;
              return (
                <motion.div
                  key={g.title}
                  initial={{ opacity: 0, y: 16 }}
                  whileInView={{ opacity: 1, y: 0 }}
                  viewport={{ once: true, margin: '-60px' }}
                  transition={{ duration: 0.4, delay: i * 0.08 }}
                  className="flex gap-4 p-5 rounded-2xl bg-white border border-slate-200"
                >
                  <div className="shrink-0 w-11 h-11 rounded-xl bg-emerald-50 border border-emerald-200 flex items-center justify-center">
                    <Icon className="w-5 h-5 text-emerald-700" />
                  </div>
                  <div>
                    <h3 className="font-black tracking-tight">{g.title}</h3>
                    <p className="mt-1 text-sm text-slate-600 leading-relaxed">{g.desc}</p>
                  </div>
                </motion.div>
              );
            })}

            <div className="flex items-center gap-2 px-1 pt-1 text-xs font-mono text-slate-400">
              <span>Supported today:</span>
              <span className="px-2 py-0.5 rounded-full bg-white border border-slate-200 text-slate-600 font-semibold">
                Meta Ads
              </span>
              <span className="px-2 py-0.5 rounded-full bg-white border border-slate-200 text-slate-600 font-semibold">
                LinkedIn Ads
              </span>
            </div>
          </div>

          {/* ── The actual WhatsApp exchange ─────────────────────── */}
          <motion.div
            initial={{ opacity: 0, y: 16 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, margin: '-60px' }}
            transition={{ duration: 0.45 }}
            className="rounded-[28px] bg-slate-950 p-5 sm:p-6 shadow-[0_30px_80px_-30px_rgba(2,6,23,0.6)]"
          >
            <div className="flex items-center gap-2 mb-5 px-1">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
              <span className="text-[11px] font-mono font-bold uppercase tracking-[0.2em] text-emerald-400">
                WhatsApp — ad approval
              </span>
            </div>

            <div className="space-y-3">
              {THREAD.map((m, i) => {
                const isYou = m.from === 'you';
                return (
                  <div key={i} className={`flex ${isYou ? 'justify-end' : 'justify-start'}`}>
                    <div
                      className={`max-w-[85%] px-4 py-3 text-sm leading-relaxed whitespace-pre-line shadow-sm ${
                        isYou
                          ? 'bg-emerald-600 text-white rounded-2xl rounded-br-md'
                          : 'bg-white text-slate-800 rounded-2xl rounded-bl-md'
                      }`}
                    >
                      {m.text}
                    </div>
                  </div>
                );
              })}
            </div>
          </motion.div>
        </div>
      </div>
    </section>
  );
};
