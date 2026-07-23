import React from 'react';
import { motion } from 'motion/react';
import { Zap, ArrowRight, Globe, Cpu, MessageSquare, Share2 } from 'lucide-react';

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
  return (
    <section id="problem" className="py-24 bg-white text-slate-900 border-b border-slate-200 relative overflow-hidden">
      {/* Micro-Grid Background */}
      <div className="absolute inset-0 bg-[linear-gradient(to_right,#00000008_1px,transparent_1px),linear-gradient(to_bottom,#00000008_1px,transparent_1px)] bg-[size:3rem_3rem] pointer-events-none" />

      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">

        {/* Section Title Header */}
        <div className="text-center max-w-3xl mx-auto mb-16">
          <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-emerald-50 border border-emerald-300 text-emerald-800 text-xs font-mono font-bold uppercase tracking-wider mb-4 shadow-sm">
            <Zap className="w-3.5 h-3.5 text-emerald-600" />
            <span>How It Works</span>
          </div>
          <h2 className="text-3xl sm:text-5xl font-black tracking-tight text-slate-900 leading-tight">
            How Autonomous Content Ops <br className="hidden sm:inline" />
            <span className="text-transparent bg-clip-text bg-gradient-to-r from-emerald-600 via-teal-600 to-emerald-800">
              Replaces the 15-Hour Manual Grind
            </span>
          </h2>
          <p className="mt-4 text-base sm:text-lg text-slate-600">
            From a domain URL to a published, multi-channel release — four steps, once a day.
          </p>
        </div>

        {/* Step Grid */}
        <div className="max-w-6xl mx-auto grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6">
          {STEPS.map((step, idx) => {
            const Icon = step.icon;
            return (
              <motion.div
                key={step.badge}
                initial={{ opacity: 0, y: 20 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, margin: '-80px' }}
                transition={{ duration: 0.5, delay: idx * 0.1 }}
                className="relative p-6 rounded-2xl bg-[#FAFAF8] border border-slate-200 hover:border-emerald-300 hover:shadow-lg transition-all duration-300"
              >
                <div className="w-11 h-11 rounded-xl bg-emerald-600 text-white flex items-center justify-center mb-4 shadow-sm shadow-emerald-600/20">
                  <Icon className="w-5 h-5" />
                </div>
                <div className="flex items-center gap-2 text-[11px] font-mono font-bold text-emerald-700 tracking-wider uppercase mb-2">
                  <span>{step.badge}</span>
                  <span className="text-emerald-300">•</span>
                  <span className="text-slate-400 normal-case font-semibold">{step.time}</span>
                </div>
                <h3 className="text-base font-bold text-slate-900 mb-2">{step.title}</h3>
                <p className="text-sm text-slate-600 leading-relaxed">{step.desc}</p>

                {idx < STEPS.length - 1 && (
                  <ArrowRight className="hidden lg:block absolute top-9 -right-4 w-5 h-5 text-emerald-300" />
                )}
              </motion.div>
            );
          })}
        </div>

        {/* Comparison Metrics Summary Bar */}
        <div className="mt-12 max-w-4xl mx-auto grid grid-cols-2 md:grid-cols-4 gap-4 font-mono text-xs">
          {METRICS.map((m) => (
            <div key={m.label} className="p-4 rounded-2xl bg-[#FAFAF8] border border-slate-200 text-center">
              <span className="text-slate-400 text-[10px] uppercase font-bold block mb-1">{m.label}</span>
              <div className="flex items-center justify-center gap-2">
                <span className="text-rose-500 line-through font-bold">{m.before}</span>
                <ArrowRight className="w-3 h-3 text-emerald-600" />
                <span className="text-emerald-800 font-black text-base">{m.after}</span>
              </div>
            </div>
          ))}
        </div>

      </div>
    </section>
  );
};
