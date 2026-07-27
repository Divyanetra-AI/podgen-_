import React from 'react';
import { motion } from 'motion/react';
import { Check, Clock } from 'lucide-react';
import { operationsWorkflow } from '../data/landingData';

export const OperationsLayer: React.FC = () => {
  return (
    <section
      id="operations"
      className="py-24 bg-[#FAFAF8] text-slate-900 border-b border-slate-200 relative overflow-hidden"
    >
      <div className="absolute inset-0 bg-[linear-gradient(to_right,#0000000a_1px,transparent_1px),linear-gradient(to_bottom,#0000000a_1px,transparent_1px)] bg-[size:4rem_4rem] pointer-events-none" />

      <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">
        {/* ── Header ─────────────────────────────────────────────── */}
        <div className="text-center max-w-2xl mx-auto mb-16">
          <div className="inline-flex items-center gap-2 px-3.5 py-1 rounded-full bg-white border border-emerald-200 text-emerald-800 text-[11px] font-mono font-bold uppercase tracking-[0.18em] mb-5 shadow-sm">
            <Clock className="w-3.5 h-3.5 text-emerald-600" />
            <span>Daily orchestration</span>
          </div>
          <h2 className="text-3xl sm:text-5xl font-black tracking-tight leading-[1.05]">
            Ten minutes, start to
            <span className="text-transparent bg-clip-text bg-gradient-to-r from-emerald-600 to-teal-600">
              {' '}published
            </span>
            .
          </h2>
          <p className="mt-5 text-base sm:text-lg text-slate-600 leading-relaxed">
            No tool to open. The whole publishing engine runs on one thread — and you send
            exactly one message.
          </p>
        </div>

        {/* ── The morning, as it actually happens ──────────────────
             A timestamped thread rather than three side-by-side cards.
             The times are the real story here (08:00 → 08:10), so they
             form the spine; the messages sit on the side that sent them,
             which is what makes it read as a conversation instead of a
             feature list. ─────────────────────────────────────────── */}
        <div className="relative">
          {operationsWorkflow.map((step, idx) => {
            const isYou = step.from === 'you';
            return (
              <motion.div
                key={step.step}
                initial={{ opacity: 0, y: 18 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, margin: '-60px' }}
                transition={{ duration: 0.45, delay: idx * 0.1 }}
                className="lg:grid lg:grid-cols-[110px_1fr] lg:gap-10"
              >
                {/* Timestamp — the spine's label */}
                <div className="lg:text-right lg:pt-0.5">
                  <span className="font-mono text-sm font-bold text-slate-900">{step.time}</span>
                </div>

                {/* Spine + content. last:border-transparent stops the line at
                    the final node instead of trailing past it. */}
                <div
                  className={`relative border-l border-slate-200 pl-7 sm:pl-8 pb-14 mt-2 lg:mt-0 ${
                    idx === operationsWorkflow.length - 1 ? 'border-transparent pb-0' : ''
                  }`}
                >
                  <span
                    className={`absolute -left-[6px] top-1.5 w-3 h-3 rounded-full ring-4 ring-[#FAFAF8] ${
                      isYou ? 'bg-slate-900' : 'bg-emerald-600'
                    }`}
                  />

                  <div className="flex flex-wrap items-center gap-2.5">
                    <h3 className="text-lg sm:text-xl font-black tracking-tight">{step.title}</h3>
                    <span
                      className={`text-[10px] font-mono font-bold uppercase tracking-wider px-2 py-0.5 rounded-full border ${
                        isYou
                          ? 'text-slate-600 border-slate-300 bg-white'
                          : 'text-emerald-700 border-emerald-200 bg-emerald-50'
                      }`}
                    >
                      {isYou ? 'You' : 'Automated'}
                    </span>
                  </div>

                  <p className="mt-2 text-[15px] text-slate-600 leading-relaxed max-w-xl">
                    {step.description}
                  </p>

                  {/* One bubble, not a box inside a box inside a card. The
                      squared-off corner marks the sender, same as a real
                      chat client. */}
                  <div className={`mt-5 flex ${isYou ? 'justify-end' : 'justify-start'}`}>
                    <div
                      className={`relative max-w-md px-4 py-3 text-sm leading-relaxed shadow-sm ${
                        isYou
                          ? 'bg-emerald-600 text-white rounded-2xl rounded-br-md'
                          : 'bg-white text-slate-800 border border-slate-200 rounded-2xl rounded-bl-md'
                      }`}
                    >
                      {step.action}
                      <span
                        className={`mt-1.5 flex items-center justify-end gap-1 text-[10px] font-mono ${
                          isYou ? 'text-emerald-100' : 'text-slate-400'
                        }`}
                      >
                        {step.time.replace(' AM', '')}
                        {isYou && (
                          <>
                            <Check className="w-3 h-3 -mr-2" />
                            <Check className="w-3 h-3" />
                          </>
                        )}
                      </span>
                    </div>
                  </div>
                </div>
              </motion.div>
            );
          })}
        </div>
      </div>
    </section>
  );
};
