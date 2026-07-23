import React from 'react';
import { motion } from 'motion/react';
import { MessageSquare, ArrowRight, ShieldCheck, Cpu, Zap, CheckCircle2, Sparkles, Layers } from 'lucide-react';

interface HeroSectionProps {
  onStartApp: () => void;
  onScrollToSimulator: () => void;
}

export const HeroSection: React.FC<HeroSectionProps> = ({
  onStartApp,
  onScrollToSimulator,
}) => {
  return (
    <section className="relative pt-32 pb-20 md:pt-40 md:pb-32 overflow-hidden bg-[#FAFAF8] text-slate-900 border-b border-slate-200">
      {/* Precision Light Blueprint Grid Background */}
      <div className="absolute inset-0 bg-[linear-gradient(to_right,#0000000d_1px,transparent_1px),linear-gradient(to_bottom,#0000000d_1px,transparent_1px)] bg-[size:3.5rem_3.5rem] [mask-image:radial-gradient(ellipse_75%_60%_at_50%_35%,#000_70%,transparent_100%)] pointer-events-none" />

      {/* Subtle Emerald Radial Wash */}
      <div className="absolute top-1/3 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[700px] h-[700px] bg-emerald-500/10 blur-[130px] rounded-full pointer-events-none" />

      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">
        <div className="text-center max-w-4xl mx-auto">
          
          {/* Eyebrow Badge */}
          <motion.div
            initial={{ opacity: 0, y: -20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5 }}
            className="inline-flex items-center gap-2.5 px-4 py-2 rounded-full bg-emerald-50 border border-emerald-300 text-emerald-800 text-xs sm:text-sm font-mono mb-8 shadow-sm font-semibold"
          >
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-pulse" />
            <span>Autonomous Content Operations Engine</span>
            <span className="text-emerald-300">|</span>
            <span className="text-slate-600 font-sans font-medium">Gemini 2.5 & WhatsApp Integrated</span>
          </motion.div>

          {/* Main Display Headline matching Slide 1 */}
          <motion.h1
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, delay: 0.1 }}
            className="text-4xl sm:text-6xl md:text-7xl font-black tracking-tight text-slate-900 leading-[1.08] font-sans"
          >
            A 5-Person Content Team <br className="hidden sm:inline" />
            <span className="bg-gradient-to-r from-emerald-700 via-emerald-600 to-teal-700 bg-clip-text text-transparent">
              in Your Pocket.
            </span>
          </motion.h1>

          {/* Subtitle */}
          <motion.p
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, delay: 0.2 }}
            className="mt-6 text-lg sm:text-2xl text-slate-600 font-normal max-w-2xl mx-auto leading-relaxed"
          >
            Content operations, run entirely over <span className="text-emerald-700 font-bold underline decoration-emerald-300 underline-offset-4">WhatsApp</span>.
          </motion.p>

          {/* CTAs */}
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, delay: 0.3 }}
            className="mt-10 flex flex-col sm:flex-row items-center justify-center gap-4"
          >
            <button
              onClick={onStartApp}
              className="w-full sm:w-auto px-8 py-4 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-base shadow-xl shadow-emerald-600/25 active:scale-98 transition-all flex items-center justify-center gap-3 group cursor-pointer"
            >
              <MessageSquare className="w-5 h-5 fill-white" />
              <span>Start Your First Brief</span>
              <ArrowRight className="w-5 h-5 group-hover:translate-x-1 transition-transform" />
            </button>

            <button
              onClick={onScrollToSimulator}
              className="w-full sm:w-auto px-8 py-4 rounded-xl bg-white hover:bg-slate-50 text-slate-800 font-bold text-base border border-slate-300 hover:border-emerald-500 shadow-sm transition-all flex items-center justify-center gap-2 cursor-pointer"
            >
              <Zap className="w-5 h-5 text-emerald-600" />
              <span>Try Live Sandbox Simulator</span>
            </button>
          </motion.div>

          {/* Key Value Micro-Badges */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.8, delay: 0.4 }}
            className="mt-10 flex flex-wrap items-center justify-center gap-6 text-xs sm:text-sm text-slate-600 font-mono font-medium"
          >
            <div className="flex items-center gap-2">
              <CheckCircle2 className="w-4.5 h-4.5 text-emerald-600" />
              <span>Zero Dashboards Needed</span>
            </div>
            <div className="flex items-center gap-2">
              <CheckCircle2 className="w-4.5 h-4.5 text-emerald-600" />
              <span>Two Text Replies a Day</span>
            </div>
            <div className="flex items-center gap-2">
              <CheckCircle2 className="w-4.5 h-4.5 text-emerald-600" />
              <span>SEO, Audio & Social Fan-out</span>
            </div>
          </motion.div>
        </div>

        {/* Hero Interactive Phone Blueprint Visual (Recreating Slide 1 with high precision in Light Theme) */}
        <motion.div
          initial={{ opacity: 0, scale: 0.96, y: 30 }}
          animate={{ opacity: 1, scale: 1, y: 0 }}
          transition={{ duration: 0.8, delay: 0.4 }}
          className="mt-16 relative max-w-4xl mx-auto"
        >
          {/* Outer Circuit Frame Graphic */}
          <div className="relative rounded-3xl bg-white border border-slate-200 p-6 sm:p-10 shadow-2xl shadow-slate-200 overflow-hidden">
            
            {/* SVG Circuit Blueprint Overlay */}
            <svg
              className="absolute inset-0 w-full h-full opacity-15 pointer-events-none"
              xmlns="http://www.w3.org/2000/svg"
            >
              <pattern id="circuit-pattern-light" width="200" height="200" patternUnits="userSpaceOnUse">
                <path d="M 20 20 L 80 20 L 80 80 M 80 80 L 140 80 L 140 140 M 140 140 L 180 140" fill="none" stroke="#059669" strokeWidth="1.5" strokeDasharray="3,3" />
                <circle cx="20" cy="20" r="3" fill="#059669" />
                <circle cx="180" cy="140" r="3" fill="#059669" />
                <path d="M 180 20 L 120 20 L 120 180" fill="none" stroke="#10B981" strokeWidth="1.5" opacity="0.6" />
              </pattern>
              <rect width="100%" height="100%" fill="url(#circuit-pattern-light)" />
            </svg>

            {/* Glowing Pipeline Nodes flowing left and right */}
            <div className="grid grid-cols-1 md:grid-cols-12 gap-8 items-center relative z-10">
              
              {/* Left Column: Business Input */}
              <div className="md:col-span-3 space-y-4">
                <div className="p-4 rounded-2xl bg-emerald-50/60 border border-emerald-200 shadow-sm">
                  <div className="text-xs font-mono text-emerald-800 font-bold mb-1 flex items-center justify-between">
                    <span>STEP 01</span>
                    <span className="w-2 h-2 rounded-full bg-emerald-600" />
                  </div>
                  <h4 className="text-sm font-bold text-slate-900">Your Domain URL</h4>
                  <p className="text-xs text-slate-600 mt-1">One-time ingestion reads brand voice & audience profile.</p>
                </div>

                <div className="p-4 rounded-2xl bg-emerald-50/60 border border-emerald-200 shadow-sm">
                  <div className="text-xs font-mono text-emerald-800 font-bold mb-1 flex items-center justify-between">
                    <span>STEP 02</span>
                    <span className="w-2 h-2 rounded-full bg-emerald-600" />
                  </div>
                  <h4 className="text-sm font-bold text-slate-900">8:00 AM Prompt</h4>
                  <p className="text-xs text-slate-600 mt-1">AI sends 3 researched topic proposals to WhatsApp.</p>
                </div>
              </div>

              {/* Center Column: Phone Device Frame */}
              <div className="md:col-span-6 flex justify-center">
                <div className="w-full max-w-xs sm:max-w-sm rounded-[2.5rem] bg-slate-900 p-3 sm:p-4 shadow-2xl border-4 border-slate-800 relative group hover:border-emerald-500 transition-all duration-500">
                  {/* Notch / Speaker */}
                  <div className="w-28 h-4 bg-slate-800 rounded-full mx-auto mb-3 flex items-center justify-center">
                    <div className="w-10 h-1 bg-slate-700 rounded-full" />
                  </div>

                  {/* WhatsApp Screen Content (Authentic Light WhatsApp UI) */}
                  <div className="rounded-[1.8rem] bg-[#E5DDD5] p-4 text-left border border-slate-300 overflow-hidden relative shadow-inner">
                    {/* WhatsApp Header */}
                    <div className="flex items-center gap-3 pb-3 border-b border-slate-300/80 mb-3 bg-[#075E54] text-white p-2.5 -mx-4 -mt-4 rounded-t-[1.8rem]">
                      <div className="w-8 h-8 rounded-full bg-white text-[#075E54] flex items-center justify-center font-bold text-xs shadow">
                        P
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-1.5">
                          <h5 className="text-xs font-bold text-white truncate">Podgen Agent</h5>
                          <span className="w-1.5 h-1.5 rounded-full bg-emerald-300" />
                        </div>
                        <p className="text-[10px] text-emerald-100">Autonomous Content Desk</p>
                      </div>
                      <span className="text-[10px] text-emerald-200 font-mono">08:02 AM</span>
                    </div>

                    {/* Chat Messages */}
                    <div className="space-y-3 text-xs font-sans">
                      {/* AI Message */}
                      <div className="bg-white rounded-2xl rounded-tl-xs p-3 text-slate-800 border border-slate-200 shadow-sm">
                        <p className="text-emerald-700 font-bold mb-1 text-[11px] font-mono">
                          ⚡ Today's SEO Brief Ready
                        </p>
                        <p className="leading-snug text-slate-700">
                          Target Keyword: <span className="text-slate-900 font-bold">"Scaling Content Operations"</span>
                          <br />
                          SEO Score: <span className="text-emerald-700 font-bold">98/100</span>
                        </p>
                        <div className="mt-2 text-[10px] bg-slate-50 p-2 rounded-lg border border-slate-200 flex justify-between items-center text-slate-600 font-mono">
                          <span>Length: 1,420 words</span>
                          <span className="text-emerald-700 font-bold">Audio: 3m 40s</span>
                        </div>
                        <p className="mt-2 text-[11px] text-slate-600">Reply <span className="text-emerald-800 font-bold">"APPROVE"</span> to publish to Blog, Podcast, LinkedIn & X.</p>
                      </div>

                      {/* User Reply */}
                      <div className="flex justify-end">
                        <div className="bg-[#DCF8C6] text-slate-900 rounded-2xl rounded-tr-xs p-2.5 px-3.5 shadow-sm border border-emerald-200">
                          <p className="font-bold text-xs tracking-wide">APPROVE</p>
                          <span className="text-[9px] text-slate-500 block text-right mt-0.5">08:03 AM ✓✓</span>
                        </div>
                      </div>

                      {/* AI Confirmation */}
                      <div className="bg-white rounded-2xl rounded-tl-xs p-3 text-slate-800 border border-emerald-400 shadow-sm">
                        <p className="text-emerald-700 font-bold text-[11px] flex items-center gap-1.5">
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                          <span>Published Across 4 Channels!</span>
                        </p>
                        <p className="text-[10px] text-slate-600 mt-1">Blog live • Audio Podcast rendered • LinkedIn carousel generated</p>
                      </div>
                    </div>
                  </div>
                </div>
              </div>

              {/* Right Column: Automated Output */}
              <div className="md:col-span-3 space-y-4">
                <div className="p-4 rounded-2xl bg-emerald-50/60 border border-emerald-200 shadow-sm">
                  <div className="text-xs font-mono text-emerald-800 font-bold mb-1 flex items-center justify-between">
                    <span>STEP 03</span>
                    <span className="w-2 h-2 rounded-full bg-emerald-600" />
                  </div>
                  <h4 className="text-sm font-bold text-slate-900">1-Click Approval</h4>
                  <p className="text-xs text-slate-600 mt-1">Reply "APPROVE" to trigger multi-channel distribution.</p>
                </div>

                <div className="p-4 rounded-2xl bg-emerald-50/60 border border-emerald-200 shadow-sm">
                  <div className="text-xs font-mono text-emerald-800 font-bold mb-1 flex items-center justify-between">
                    <span>STEP 04</span>
                    <span className="w-2 h-2 rounded-full bg-emerald-600" />
                  </div>
                  <h4 className="text-sm font-bold text-slate-900">Full Multi-Channel Fanout</h4>
                  <p className="text-xs text-slate-600 mt-1">Blog + Gemini TTS Podcast + LinkedIn + X + Ads.</p>
                </div>
              </div>

            </div>
          </div>
        </motion.div>
      </div>
    </section>
  );
};
