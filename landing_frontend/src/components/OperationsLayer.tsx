import React from 'react';
import { motion } from 'motion/react';
import { MessageSquare, Zap, Globe, CheckCircle2, Clock, Send, ShieldCheck, ArrowRight } from 'lucide-react';
import { operationsWorkflow } from '../data/landingData';

export const OperationsLayer: React.FC = () => {
  return (
    <section id="operations" className="py-24 bg-white text-slate-900 border-b border-slate-200 relative overflow-hidden">
      {/* Background Accent Lines */}
      <div className="absolute inset-0 bg-[linear-gradient(to_right,#0000000a_1px,transparent_1px),linear-gradient(to_bottom,#0000000a_1px,transparent_1px)] bg-[size:4rem_4rem] pointer-events-none" />

      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">
        
        {/* Header */}
        <div className="text-center max-w-3xl mx-auto mb-16">
          <div className="inline-flex items-center gap-2 px-3.5 py-1 rounded-full bg-emerald-50 border border-emerald-300 text-emerald-800 text-xs font-mono font-bold uppercase tracking-wider mb-4">
            <Clock className="w-3.5 h-3.5 text-emerald-600" />
            <span>Daily Orchestration</span>
          </div>
          <h2 className="text-3xl sm:text-5xl font-black tracking-tight text-slate-900">
            How Operations Run Every Day
          </h2>
          <p className="mt-4 text-base sm:text-lg text-slate-600">
            No complex tools to open. You manage the entire media publishing engine with two simple WhatsApp text messages.
          </p>
        </div>

        {/* 3 Step Process Grid */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-8 relative">
          
          {/* Connector line for desktop */}
          <div className="hidden md:block absolute top-1/2 left-0 right-0 h-0.5 bg-slate-200 -z-0 -translate-y-6" />

          {operationsWorkflow.map((step, idx) => (
            <motion.div
              key={step.step}
              initial={{ opacity: 0, y: 20 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.5, delay: idx * 0.15 }}
              className="relative z-10 rounded-3xl bg-[#FAFAF8] border border-slate-200 p-8 shadow-md hover:border-emerald-500 hover:shadow-xl transition-all flex flex-col justify-between"
            >
              <div>
                {/* Step Badge */}
                <div className="flex items-center justify-between mb-6">
                  <span className="w-12 h-12 rounded-2xl bg-emerald-600 text-white font-black text-lg flex items-center justify-center font-mono shadow-md">
                    {step.step}
                  </span>
                  <span className="text-xs font-mono font-bold text-emerald-800 bg-emerald-100 px-3 py-1 rounded-full border border-emerald-300">
                    {step.time}
                  </span>
                </div>

                <h3 className="text-xl font-bold text-slate-900 mb-2">
                  {step.title}
                </h3>
                <p className="text-sm text-slate-600 leading-relaxed mb-6">
                  {step.description}
                </p>

                {/* Simulated WhatsApp Bubble Box */}
                <div className="p-4 rounded-2xl bg-white border border-slate-200 shadow-sm font-sans text-xs space-y-2">
                  <div className="flex items-center justify-between text-[10px] text-slate-400 font-mono mb-1">
                    <span>WHATSAPP MESSAGING PROTOCOL</span>
                    <span className="text-emerald-700 font-bold">AUTOMATED</span>
                  </div>
                  <p className="text-slate-800 font-medium leading-normal bg-slate-50 p-2.5 rounded-lg border border-slate-100 italic">
                    "{step.action}"
                  </p>
                </div>
              </div>

              <div className="mt-6 pt-4 border-t border-slate-200 flex items-center gap-2 text-xs text-emerald-800 font-bold font-mono">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                <span>Zero Latency Execution</span>
              </div>
            </motion.div>
          ))}

        </div>

      </div>
    </section>
  );
};
