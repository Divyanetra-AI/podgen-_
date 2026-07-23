import React, { useState } from 'react';
import { motion } from 'motion/react';
import { Globe, ArrowRight, CheckCircle2, Sparkles, Database, FileText, Bot } from 'lucide-react';

export const BrandIngestionDemo: React.FC = () => {
  const [inputUrl, setInputUrl] = useState('acme.com');
  const [isIngesting, setIsIngesting] = useState(false);
  const [ingested, setIngested] = useState(false);

  const handleSimulateIngest = (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputUrl) return;
    setIsIngesting(true);
    setIngested(false);

    setTimeout(() => {
      setIsIngesting(false);
      setIngested(true);
    }, 1200);
  };

  return (
    <section id="ingestion" className="py-24 bg-[#FAFAF8] text-slate-900 border-b border-slate-200 relative overflow-hidden">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">
        
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-12 items-center">
          
          {/* Left Column: Information */}
          <div className="lg:col-span-6 space-y-6">
            <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-emerald-50 border border-emerald-300 text-emerald-800 text-xs font-mono font-bold uppercase tracking-wider">
              <Globe className="w-3.5 h-3.5 text-emerald-600" />
              <span>Step 0: One-Time Onboarding</span>
            </div>

            <h2 className="text-3xl sm:text-5xl font-black tracking-tight text-slate-900 leading-tight">
              30-Second Brand Ingestion & Voice Profiling
            </h2>

            <p className="text-slate-600 text-base sm:text-lg leading-relaxed">
              No long intake forms or tedious setup. Enter your domain, and Podgen’s reasoning crawler parses your existing articles, landing pages, and tone guidelines into a persistent memory matrix.
            </p>

            <div className="space-y-4 font-sans text-sm pt-2">
              <div className="flex items-start gap-3 p-3 rounded-2xl bg-white border border-slate-200 shadow-sm">
                <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
                <div>
                  <h5 className="font-bold text-slate-900">Automatic Tone Calibration</h5>
                  <p className="text-xs text-slate-600">Extracts formal vs conversational style, jargon preferences, and key taboos.</p>
                </div>
              </div>

              <div className="flex items-start gap-3 p-3 rounded-2xl bg-white border border-slate-200 shadow-sm">
                <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
                <div>
                  <h5 className="font-bold text-slate-900">Competitive Keyword Map</h5>
                  <p className="text-xs text-slate-600">Maps out high-intent search vectors your business should own.</p>
                </div>
              </div>
            </div>
          </div>

          {/* Right Column: Interactive Simulator Box */}
          <div className="lg:col-span-6 bg-white border border-slate-200 rounded-3xl p-6 sm:p-8 shadow-2xl relative">
            <div className="flex items-center gap-2 mb-6 text-xs font-mono font-bold text-emerald-800 bg-emerald-50 px-3 py-1 rounded-full border border-emerald-200 w-fit">
              <Sparkles className="w-3.5 h-3.5 text-emerald-600" />
              <span>TEST THE INGESTION ENGINE</span>
            </div>

            <form onSubmit={handleSimulateIngest} className="space-y-4">
              <div>
                <label className="block text-xs font-mono font-bold text-slate-700 uppercase mb-2">
                  Enter Your Company Website URL
                </label>
                <div className="flex gap-2">
                  <div className="relative flex-1">
                    <Globe className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={inputUrl}
                      onChange={(e) => setInputUrl(e.target.value)}
                      placeholder="e.g., mycompany.com"
                      className="w-full pl-10 pr-4 py-3 bg-slate-50 border border-slate-300 rounded-xl text-slate-900 text-sm focus:outline-none focus:border-emerald-600 focus:bg-white font-mono transition-colors"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={isIngesting}
                    className="px-6 py-3 bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-sm rounded-xl transition-all shadow-md active:scale-98 disabled:opacity-50 cursor-pointer flex items-center gap-2"
                  >
                    {isIngesting ? (
                      <>
                        <span className="w-4 h-4 rounded-full border-2 border-white border-t-transparent animate-spin" />
                        <span>Parsing...</span>
                      </>
                    ) : (
                      <>
                        <span>Ingest</span>
                        <ArrowRight className="w-4 h-4" />
                      </>
                    )}
                  </button>
                </div>
              </div>
            </form>

            {/* Results Display */}
            {ingested && (
              <motion.div
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                className="mt-6 p-5 rounded-2xl bg-emerald-50 border border-emerald-300 text-slate-900 space-y-3 font-mono text-xs"
              >
                <div className="flex items-center justify-between border-b border-emerald-200 pb-2">
                  <span className="font-bold text-emerald-900 flex items-center gap-1.5">
                    <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                    BRAND MEMORY MATRIX GENERATED
                  </span>
                  <span className="text-[10px] text-emerald-700">0.82s</span>
                </div>

                <div className="grid grid-cols-2 gap-3 text-[11px]">
                  <div className="bg-white p-2.5 rounded-lg border border-emerald-200">
                    <span className="text-slate-400 block text-[9px]">EXTRACTED TONE</span>
                    <span className="font-bold text-slate-900">Authoritative & Pragmatic</span>
                  </div>
                  <div className="bg-white p-2.5 rounded-lg border border-emerald-200">
                    <span className="text-slate-400 block text-[9px]">TARGET AUDIENCE</span>
                    <span className="font-bold text-slate-900">Founders & B2B Executives</span>
                  </div>
                </div>

                <p className="text-slate-700 text-[11px] font-sans pt-1">
                  Ready! Your AI agent is now configured to write with 100% voice fidelity.
                </p>
              </motion.div>
            )}

            {!ingested && !isIngesting && (
              <div className="mt-6 p-6 rounded-2xl border border-dashed border-slate-300 text-center text-slate-500 font-mono text-xs">
                Enter any domain above to simulate real-time AI knowledge graph generation.
              </div>
            )}
          </div>

        </div>

      </div>
    </section>
  );
};
