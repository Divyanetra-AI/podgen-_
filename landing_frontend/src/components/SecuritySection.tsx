import React from 'react';
import { motion } from 'motion/react';
import { ShieldCheck, Lock, Key, Database, FileCheck, CheckCircle2 } from 'lucide-react';
import { securityFeatures } from '../data/landingData';

export const SecuritySection: React.FC = () => {
  return (
    <section id="security" className="py-24 bg-[#FAFAF8] text-slate-900 border-b border-slate-200 relative overflow-hidden">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">
        
        {/* Header */}
        <div className="text-center max-w-3xl mx-auto mb-16">
          <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-emerald-50 border border-emerald-300 text-emerald-800 text-xs font-mono font-bold uppercase tracking-wider mb-4">
            <Lock className="w-3.5 h-3.5 text-emerald-600" />
            <span>Enterprise Safeguards</span>
          </div>
          <h2 className="text-3xl sm:text-5xl font-black tracking-tight text-slate-900">
            Enterprise-Grade Security & Isolation
          </h2>
          <p className="mt-4 text-base sm:text-lg text-slate-600">
            Your brand assets, proprietary memory matrices, and audience profiles are isolated in private dedicated tenant vaults.
          </p>
        </div>

        {/* Security Grid */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
          {securityFeatures.map((sec, idx) => (
            <motion.div
              key={sec.title}
              initial={{ opacity: 0, y: 20 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.4, delay: idx * 0.1 }}
              className="rounded-2xl bg-white border border-slate-200 p-6 shadow-md hover:border-emerald-500 hover:shadow-xl transition-all flex flex-col justify-between"
            >
              <div>
                <div className="w-10 h-10 rounded-xl bg-emerald-50 text-emerald-700 flex items-center justify-center font-bold mb-4 border border-emerald-200">
                  <ShieldCheck className="w-5 h-5" />
                </div>
                <h3 className="text-base font-bold text-slate-900 mb-2">{sec.title}</h3>
                <p className="text-xs text-slate-600 leading-relaxed mb-4">{sec.description}</p>
              </div>

              <div className="pt-3 border-t border-slate-100 text-[11px] font-mono text-emerald-700 font-bold flex items-center gap-1.5">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                <span>{sec.badge}</span>
              </div>
            </motion.div>
          ))}
        </div>

      </div>
    </section>
  );
};
