import React, { useState } from 'react';
import { motion } from 'motion/react';
import { Share2, Linkedin, Twitter, Mail, CheckCircle2, ArrowRight } from 'lucide-react';

export const SocialAdaptationDesk: React.FC = () => {
  const [activePlatform, setActivePlatform] = useState<'linkedin' | 'x' | 'newsletter'>('linkedin');

  return (
    <section id="social" className="py-24 bg-white text-slate-900 border-b border-slate-200 relative overflow-hidden">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">
        
        {/* Header */}
        <div className="text-center max-w-3xl mx-auto mb-16">
          <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-emerald-50 border border-emerald-300 text-emerald-800 text-xs font-mono font-bold uppercase tracking-wider mb-4">
            <Share2 className="w-3.5 h-3.5 text-emerald-600" />
            <span>Pillar 03: Omni-Channel Social</span>
          </div>
          <h2 className="text-3xl sm:text-5xl font-black tracking-tight text-slate-900">
            One Brief, Every Social Channel
          </h2>
          <p className="mt-4 text-base sm:text-lg text-slate-600">
            NetraSocial doesn't just cross-post; it reformats every piece of content according to platform-native engagement algorithms.
          </p>
        </div>

        {/* Platform Selector Tabs */}
        <div className="flex items-center justify-center gap-3 max-w-md mx-auto mb-12">
          <button
            onClick={() => setActivePlatform('linkedin')}
            className={`flex items-center gap-2 px-5 py-3 rounded-2xl border font-bold text-xs transition-all cursor-pointer ${
              activePlatform === 'linkedin'
                ? 'bg-blue-600 border-blue-600 text-white shadow-md'
                : 'bg-white border-slate-200 text-slate-700 hover:border-slate-300'
            }`}
          >
            <Linkedin className="w-4 h-4" />
            <span>LinkedIn Carousel</span>
          </button>

          <button
            onClick={() => setActivePlatform('x')}
            className={`flex items-center gap-2 px-5 py-3 rounded-2xl border font-bold text-xs transition-all cursor-pointer ${
              activePlatform === 'x'
                ? 'bg-slate-900 border-slate-900 text-white shadow-md'
                : 'bg-white border-slate-200 text-slate-700 hover:border-slate-300'
            }`}
          >
            <Twitter className="w-4 h-4" />
            <span>X / Twitter Thread</span>
          </button>

          <button
            onClick={() => setActivePlatform('newsletter')}
            className={`flex items-center gap-2 px-5 py-3 rounded-2xl border font-bold text-xs transition-all cursor-pointer ${
              activePlatform === 'newsletter'
                ? 'bg-emerald-600 border-emerald-600 text-white shadow-md'
                : 'bg-white border-slate-200 text-slate-700 hover:border-slate-300'
            }`}
          >
            <Mail className="w-4 h-4" />
            <span>Substack Digest</span>
          </button>
        </div>

        {/* Preview Card */}
        <div className="max-w-3xl mx-auto bg-[#FAFAF8] border border-slate-200 rounded-3xl p-6 sm:p-8 shadow-xl font-sans">
          {activePlatform === 'linkedin' && (
            <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-4">
              <div className="flex items-center gap-3 border-b border-slate-200 pb-4">
                <div className="w-10 h-10 rounded-full bg-blue-600 text-white flex items-center justify-center font-bold text-sm">
                  IN
                </div>
                <div>
                  <h4 className="text-sm font-bold text-slate-900">LinkedIn PDF Carousel Generator</h4>
                  <p className="text-xs text-slate-500 font-mono">Auto-formatted into 6 high-converting slides</p>
                </div>
              </div>
              <div className="bg-white p-5 rounded-2xl border border-slate-200 text-sm text-slate-800 space-y-3">
                <p className="font-bold text-slate-900">📌 Slide 1: 5 Ways Enterprise AI is Changing Content Workflows</p>
                <p className="text-slate-600 text-xs">Swipe to read the breakdown for founders and marketing leaders 👉</p>
                <div className="p-3 bg-blue-50 border border-blue-200 rounded-xl text-blue-900 font-mono text-xs flex justify-between">
                  <span>Carousel PDF Ready</span>
                  <span className="font-bold">DOWNLOAD / DISPATCH</span>
                </div>
              </div>
            </motion.div>
          )}

          {activePlatform === 'x' && (
            <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-4">
              <div className="flex items-center gap-3 border-b border-slate-200 pb-4">
                <div className="w-10 h-10 rounded-full bg-slate-900 text-white flex items-center justify-center font-bold text-sm">
                  𝕏
                </div>
                <div>
                  <h4 className="text-sm font-bold text-slate-900">X Viral Thread Format</h4>
                  <p className="text-xs text-slate-500 font-mono">Hook-driven 5-tweet structure</p>
                </div>
              </div>
              <div className="bg-white p-5 rounded-2xl border border-slate-200 text-sm text-slate-800 space-y-3">
                <p className="font-semibold text-slate-900">
                  1/5 Most founders spend 15 hours a week writing content. Here is how autonomous agent pipelines cut that to 2 minutes a day over WhatsApp 👇
                </p>
              </div>
            </motion.div>
          )}

          {activePlatform === 'newsletter' && (
            <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-4">
              <div className="flex items-center gap-3 border-b border-slate-200 pb-4">
                <div className="w-10 h-10 rounded-full bg-emerald-600 text-white flex items-center justify-center font-bold text-sm">
                  ✉️
                </div>
                <div>
                  <h4 className="text-sm font-bold text-slate-900">Executive Newsletter Digest</h4>
                  <p className="text-xs text-slate-500 font-mono">Ready for Substack, ConvertKit, or Mailchimp</p>
                </div>
              </div>
              <div className="bg-white p-5 rounded-2xl border border-slate-200 text-sm text-slate-800 space-y-2">
                <p className="font-bold text-slate-900">Subject: This week's core breakdown + audio briefing inside</p>
                <p className="text-slate-600 text-xs">Hey team, here is your 3-minute executive summary of our latest research...</p>
              </div>
            </motion.div>
          )}
        </div>

      </div>
    </section>
  );
};
