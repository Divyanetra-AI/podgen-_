import React, { useState } from 'react';
import { motion } from 'motion/react';
import { Search, CheckCircle2, FileText, Sparkles, TrendingUp, BarChart3, Bot, ArrowUpRight } from 'lucide-react';

export const SEOEditorialDesk: React.FC = () => {
  const [activeTab, setActiveTab] = useState<'article' | 'citations' | 'metadata'>('article');

  return (
    <section id="seo" className="py-24 bg-white text-slate-900 border-b border-slate-200 relative overflow-hidden">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">
        
        {/* Header */}
        <div className="text-center max-w-3xl mx-auto mb-16">
          <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-emerald-50 border border-emerald-300 text-emerald-800 text-xs font-mono font-bold uppercase tracking-wider mb-4">
            <Search className="w-3.5 h-3.5 text-emerald-600" />
            <span>Pillar 01: Long-Form SEO</span>
          </div>
          <h2 className="text-3xl sm:text-5xl font-black tracking-tight text-slate-900">
            SEO Editorial Desk Powered by Gemini 2.5
          </h2>
          <p className="mt-4 text-base sm:text-lg text-slate-600">
            Generate 1,500+ word rank-ready articles grounded in real-time Google Search data, with complete schema markup and automated interlinking.
          </p>
        </div>

        {/* Dashboard Frame Mockup */}
        <div className="max-w-5xl mx-auto rounded-3xl bg-[#FAFAF8] border border-slate-300 p-6 sm:p-8 shadow-2xl overflow-hidden">
          
          {/* Top Bar with Metrics */}
          <div className="flex flex-wrap items-center justify-between gap-4 pb-6 border-b border-slate-200">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-emerald-600 text-white flex items-center justify-center font-bold shadow-md">
                <FileText className="w-5 h-5" />
              </div>
              <div>
                <h4 className="text-base font-bold text-slate-900">Draft #2841: Autonomous AI Workflows</h4>
                <p className="text-xs text-slate-500 font-mono">Target Keyword: "enterprise ai orchestration 2026"</p>
              </div>
            </div>

            <div className="flex items-center gap-4">
              <div className="text-right">
                <span className="text-[10px] font-mono text-slate-400 block uppercase">SEO Content Score</span>
                <span className="text-lg font-black font-mono text-emerald-700">98 / 100</span>
              </div>
              <div className="h-8 w-px bg-slate-200" />
              <div className="text-right">
                <span className="text-[10px] font-mono text-slate-400 block uppercase">Read Time</span>
                <span className="text-lg font-black font-mono text-slate-800">6.5 mins</span>
              </div>
            </div>
          </div>

          {/* Sub Navigation */}
          <div className="flex items-center gap-3 my-6 border-b border-slate-200 pb-3">
            <button
              onClick={() => setActiveTab('article')}
              className={`px-4 py-2 rounded-xl text-xs font-mono font-bold transition-all cursor-pointer ${
                activeTab === 'article'
                  ? 'bg-slate-900 text-white shadow-sm'
                  : 'bg-white border border-slate-200 text-slate-600 hover:text-slate-900'
              }`}
            >
              Formatted Article Draft
            </button>
            <button
              onClick={() => setActiveTab('citations')}
              className={`px-4 py-2 rounded-xl text-xs font-mono font-bold transition-all cursor-pointer ${
                activeTab === 'citations'
                  ? 'bg-slate-900 text-white shadow-sm'
                  : 'bg-white border border-slate-200 text-slate-600 hover:text-slate-900'
              }`}
            >
              Grounded Web Citations (6)
            </button>
            <button
              onClick={() => setActiveTab('metadata')}
              className={`px-4 py-2 rounded-xl text-xs font-mono font-bold transition-all cursor-pointer ${
                activeTab === 'metadata'
                  ? 'bg-slate-900 text-white shadow-sm'
                  : 'bg-white border border-slate-200 text-slate-600 hover:text-slate-900'
              }`}
            >
              Schema JSON-LD & Meta
            </button>
          </div>

          {/* Tab Content Display */}
          <div className="bg-white rounded-2xl p-6 border border-slate-200 min-h-[260px] text-slate-800 text-sm font-sans leading-relaxed">
            {activeTab === 'article' && (
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-4">
                <h3 className="text-xl font-bold text-slate-900">
                  Scaling Enterprise AI Orchestration: A Pragmatic 2026 Playbook
                </h3>
                <p className="text-slate-600">
                  As organizational workloads shift from monolithic model calls toward autonomous agent orchestration, leaders must rethink how content, code, and customer touchpoints interoperate...
                </p>

                {/* Keyword Optimization Visual Bars */}
                <div className="pt-2 border-t border-slate-100">
                  <span className="text-[10px] font-mono font-bold text-slate-400 block uppercase mb-2">KEYWORD DENSITY & AUDIT SPECTRUM</span>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 font-mono text-xs">
                    <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-200">
                      <div className="flex justify-between text-[10px] text-slate-600 mb-1">
                        <span>"enterprise ai orchestration"</span>
                        <span className="text-emerald-700 font-bold">2.4% Optimal</span>
                      </div>
                      <div className="w-full bg-slate-200 h-1.5 rounded-full overflow-hidden">
                        <div className="bg-emerald-600 h-full w-[85%]" />
                      </div>
                    </div>

                    <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-200">
                      <div className="flex justify-between text-[10px] text-slate-600 mb-1">
                        <span>"autonomous content ops"</span>
                        <span className="text-emerald-700 font-bold">1.8% Optimal</span>
                      </div>
                      <div className="w-full bg-slate-200 h-1.5 rounded-full overflow-hidden">
                        <div className="bg-emerald-600 h-full w-[70%]" />
                      </div>
                    </div>

                    <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-200">
                      <div className="flex justify-between text-[10px] text-slate-600 mb-1">
                        <span>"whatsapp workflow automation"</span>
                        <span className="text-emerald-700 font-bold">1.5% High</span>
                      </div>
                      <div className="w-full bg-slate-200 h-1.5 rounded-full overflow-hidden">
                        <div className="bg-teal-600 h-full w-[60%]" />
                      </div>
                    </div>
                  </div>
                </div>

                <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-xs font-mono text-emerald-900 flex items-center justify-between">
                  <span>⚡ AI Grounding Check: Verified against 2026 Google Search live indices.</span>
                  <span className="font-bold text-emerald-700">100% Accurate</span>
                </div>
              </motion.div>
            )}

            {activeTab === 'citations' && (
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-3 font-mono text-xs">
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 flex items-center justify-between">
                  <span>1. https://ai.google/research/2026-agentic-benchmarks</span>
                  <ArrowUpRight className="w-4 h-4 text-emerald-600" />
                </div>
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 flex items-center justify-between">
                  <span>2. https://techcrunch.com/enterprise-ai-growth-data</span>
                  <ArrowUpRight className="w-4 h-4 text-emerald-600" />
                </div>
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 flex items-center justify-between">
                  <span>3. https://arxiv.org/abs/2601.09841-gemini-tts-architectures</span>
                  <ArrowUpRight className="w-4 h-4 text-emerald-600" />
                </div>
              </motion.div>
            )}

            {activeTab === 'metadata' && (
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="font-mono text-xs bg-slate-900 text-emerald-400 p-4 rounded-xl overflow-x-auto">
                <pre>{`{
  "@context": "https://schema.org",
  "@type": "BlogPosting",
  "headline": "Scaling Enterprise AI Orchestration",
  "author": { "@type": "Organization", "name": "Podgen User" },
  "publisher": { "@type": "Organization", "name": "Brand Media" }
}`}</pre>
              </motion.div>
            )}
          </div>

        </div>

      </div>
    </section>
  );
};
