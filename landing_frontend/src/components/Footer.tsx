import React from 'react';
import { Sparkles, MessageSquare, Shield, CheckCircle2 } from 'lucide-react';

interface FooterProps {
  onStartApp: () => void;
}

export const Footer: React.FC<FooterProps> = ({ onStartApp }) => {
  return (
    <footer className="bg-slate-900 text-slate-300 py-16 border-t border-slate-800 relative font-sans">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        
        <div className="grid grid-cols-1 md:grid-cols-12 gap-8 items-center pb-12 border-b border-slate-800">
          
          {/* Brand & Tagline */}
          <div className="md:col-span-6 space-y-3">
            <div className="flex items-center gap-2">
              <div className="w-8 h-8 rounded-lg bg-emerald-500 text-slate-950 font-black text-sm flex items-center justify-center font-mono">
                P
              </div>
              <span className="text-xl font-black text-white tracking-tight">Podgen</span>
              <span className="text-[10px] font-mono uppercase bg-emerald-500/10 text-emerald-400 px-2.5 py-0.5 rounded-full border border-emerald-500/20 font-bold">
                OPERATIONS ENGINE v2.5
              </span>
            </div>
            <p className="text-slate-400 text-sm max-w-sm">
              The autonomous content operations engine for founders and lean marketing teams. Operated entirely over WhatsApp.
            </p>
          </div>

          {/* Quick Action CTA */}
          <div className="md:col-span-6 flex flex-col sm:flex-row items-center justify-end gap-4">
            <button
              onClick={onStartApp}
              className="w-full sm:w-auto px-6 py-3 rounded-xl bg-emerald-500 hover:bg-emerald-600 text-slate-950 font-bold text-sm transition-all flex items-center justify-center gap-2 shadow-lg shadow-emerald-500/20 cursor-pointer"
            >
              <MessageSquare className="w-4 h-4 fill-slate-950" />
              <span>Launch First Brief</span>
            </button>
          </div>

        </div>

        {/* Bottom Bar */}
        <div className="pt-8 flex flex-col sm:flex-row items-center justify-between text-xs font-mono text-slate-500 gap-4">
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            <span>All WhatsApp Operational Nodes Online</span>
          </div>

          <div className="flex items-center gap-6">
            <span>© 2026 Podgen Inc.</span>
            <span>Privacy Policy</span>
            <span>Terms of Service</span>
          </div>
        </div>

      </div>
    </footer>
  );
};
