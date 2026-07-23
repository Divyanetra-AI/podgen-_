import React, { useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { Cpu, Search, Volume2, Share2, ShieldCheck, ArrowRight, Check, Sparkles, Terminal } from 'lucide-react';
import { matrixCapabilities } from '../data/landingData';

export const InteractiveMatrix: React.FC = () => {
  const [activeTabId, setActiveTabId] = useState<string>('seo');

  const activeCapability = matrixCapabilities.find((c) => c.id === activeTabId) || matrixCapabilities[0];

  const getIcon = (id: string) => {
    switch (id) {
      case 'seo':
        return Search;
      case 'audio':
        return Volume2;
      case 'social':
        return Share2;
      case 'safety':
        return ShieldCheck;
      default:
        return Cpu;
    }
  };

  return (
    <section id="matrix" className="py-24 bg-[#FAFAF8] text-slate-900 border-b border-slate-200 relative overflow-hidden">
      {/* Background blueprint grid */}
      <div className="absolute inset-0 bg-[linear-gradient(to_right,#0000000a_1px,transparent_1px),linear-gradient(to_bottom,#0000000a_1px,transparent_1px)] bg-[size:3.5rem_3.5rem] pointer-events-none" />

      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">
        
        {/* Header */}
        <div className="text-center max-w-3xl mx-auto mb-16">
          <div className="inline-flex items-center gap-2 px-3.5 py-1 rounded-full bg-emerald-50 border border-emerald-300 text-emerald-800 text-xs font-mono font-bold uppercase tracking-wider mb-4">
            <Cpu className="w-3.5 h-3.5 text-emerald-600" />
            <span>Core System Architecture</span>
          </div>
          <h2 className="text-3xl sm:text-5xl font-black tracking-tight text-slate-900">
            The 4-Pillar Content Matrix
          </h2>
          <p className="mt-4 text-base sm:text-lg text-slate-600">
            Select a pillar below to inspect the underlying autonomous engine execution pipeline.
          </p>
        </div>

        {/* Tab Selection Bar */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 max-w-4xl mx-auto mb-12">
          {matrixCapabilities.map((tab) => {
            const Icon = getIcon(tab.id);
            const isActive = tab.id === activeTabId;

            return (
              <button
                key={tab.id}
                onClick={() => setActiveTabId(tab.id)}
                className={`flex items-center justify-center gap-2.5 p-4 rounded-2xl border font-bold text-sm transition-all cursor-pointer ${
                  isActive
                    ? 'bg-emerald-600 border-emerald-600 text-white shadow-lg shadow-emerald-600/20 scale-[1.02]'
                    : 'bg-white border-slate-200 text-slate-700 hover:border-emerald-300 hover:bg-slate-50'
                }`}
              >
                <Icon className={`w-4 h-4 ${isActive ? 'text-white' : 'text-emerald-600'}`} />
                <span>{tab.title}</span>
              </button>
            );
          })}
        </div>

        {/* Content Display Card */}
        <AnimatePresence mode="wait">
          <motion.div
            key={activeCapability.id}
            initial={{ opacity: 0, y: 15 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -15 }}
            transition={{ duration: 0.3 }}
            className="max-w-5xl mx-auto bg-white border border-slate-200 rounded-3xl p-6 sm:p-10 shadow-xl"
          >
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-center">
              
              {/* Left Column: Metrics & Description */}
              <div className="lg:col-span-6 space-y-6">
                <div>
                  <span className="text-xs font-mono font-bold text-emerald-700 bg-emerald-50 px-3 py-1 rounded-full border border-emerald-200">
                    PILLAR: {activeCapability.title.toUpperCase()}
                  </span>
                  <h3 className="text-2xl sm:text-3xl font-extrabold text-slate-900 mt-4">
                    {activeCapability.subtitle}
                  </h3>
                  <p className="text-slate-600 text-sm sm:text-base mt-3 leading-relaxed">
                    {activeCapability.description}
                  </p>
                </div>

                {/* Features List */}
                <div className="space-y-3 font-sans">
                  {activeCapability.features.map((feature, idx) => (
                    <div key={idx} className="flex items-center gap-3 text-slate-800 text-sm font-medium">
                      <div className="w-5 h-5 rounded-full bg-emerald-100 text-emerald-800 flex items-center justify-center shrink-0">
                        <Check className="w-3.5 h-3.5 stroke-[3]" />
                      </div>
                      <span>{feature}</span>
                    </div>
                  ))}
                </div>

                {/* Key Metric Badge */}
                <div className="pt-4 border-t border-slate-100 flex items-center gap-4">
                  <div className="px-4 py-2 bg-slate-900 text-white rounded-xl font-mono text-xs font-bold">
                    PERFORMANCE METRIC
                  </div>
                  <div className="text-emerald-700 font-bold font-mono text-sm">
                    {activeCapability.metrics}
                  </div>
                </div>
              </div>

              {/* Right Column: Interactive Blueprint Box */}
              <div className="lg:col-span-6 bg-slate-900 rounded-2xl p-6 text-slate-100 border border-slate-800 relative font-mono text-xs overflow-hidden shadow-inner">
                {/* Simulated Header */}
                <div className="flex items-center justify-between pb-4 mb-4 border-b border-slate-800 text-slate-400">
                  <div className="flex items-center gap-2">
                    <Terminal className="w-4 h-4 text-emerald-400" />
                    <span>execution_stream.log</span>
                  </div>
                  <span className="w-2 h-2 rounded-full bg-emerald-500 animate-ping" />
                </div>

                {/* Mock Engine Terminal Code */}
                <div className="space-y-2.5 text-slate-300 leading-relaxed font-mono">
                  <p className="text-emerald-400 font-bold">&gt; Initializing {activeCapability.id.toUpperCase()} pipeline...</p>
                  <p className="text-slate-400">&gt; Loading brand voice parameters from memory store.</p>
                  <p className="text-slate-200 bg-slate-800/80 p-2.5 rounded border border-slate-700">
                    <span className="text-amber-400">STATUS:</span> {activeCapability.subtitle}
                  </p>
                  <p className="text-emerald-300">&gt; Gemini 2.5 Grounded reasoning applied (0.42s latency).</p>
                  <p className="text-slate-400">&gt; Output payload generated. Ready for WhatsApp dispatch.</p>
                </div>

                {/* Visual Status Indicator */}
                <div className="mt-6 pt-4 border-t border-slate-800 flex items-center justify-between text-[11px] text-slate-400">
                  <span>Engine: Autonomous v2.5</span>
                  <span className="text-emerald-400 font-bold">STATUS: READY</span>
                </div>
              </div>

            </div>
          </motion.div>
        </AnimatePresence>

      </div>
    </section>
  );
};
