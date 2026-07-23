import React, { useState } from 'react';
import { motion } from 'motion/react';
import { Volume2, Play, Pause, Radio, Mic, Music, Sparkles, Check } from 'lucide-react';

export const InstantAudioDesk: React.FC = () => {
  const [isPlaying, setIsPlaying] = useState(false);
  const [selectedVoice, setSelectedVoice] = useState('Puck');

  const voices = [
    { id: 'Puck', name: 'Puck (Engaging Host)', style: 'Natural, Conversational' },
    { id: 'Charon', name: 'Charon (Executive Brief)', style: 'Deep, Authoritative' },
    { id: 'Kore', name: 'Kore (Tech Specialist)', style: 'Crisp, Technical' },
  ];

  return (
    <section id="audio" className="py-24 bg-[#FAFAF8] text-slate-900 border-b border-slate-200 relative overflow-hidden">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">
        
        {/* Header */}
        <div className="text-center max-w-3xl mx-auto mb-16">
          <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-emerald-50 border border-emerald-300 text-emerald-800 text-xs font-mono font-bold uppercase tracking-wider mb-4">
            <Volume2 className="w-3.5 h-3.5 text-emerald-600" />
            <span>Pillar 02: Neural Audio Engine</span>
          </div>
          <h2 className="text-3xl sm:text-5xl font-black tracking-tight text-slate-900">
            Instant Studio-Grade Audio & Podcasts
          </h2>
          <p className="mt-4 text-base sm:text-lg text-slate-600">
            Convert long-form articles into broadcast-quality audio episodes with human breathing inflections and natural conversational pace.
          </p>
        </div>

        {/* Audio Studio Interactive Console */}
        <div className="max-w-4xl mx-auto rounded-3xl bg-white border border-slate-200 p-8 shadow-2xl">
          
          <div className="grid grid-cols-1 md:grid-cols-12 gap-8 items-center">
            
            {/* Left: Player & Waveform */}
            <div className="md:col-span-7 space-y-6">
              
              <div className="flex items-center gap-4 p-4 rounded-2xl bg-slate-900 text-white shadow-lg">
                <button
                  onClick={() => setIsPlaying(!isPlaying)}
                  className="w-14 h-14 rounded-2xl bg-emerald-500 hover:bg-emerald-600 text-slate-900 flex items-center justify-center font-bold shadow-md transition-all active:scale-95 cursor-pointer shrink-0"
                >
                  {isPlaying ? <Pause className="w-6 h-6 fill-slate-900" /> : <Play className="w-6 h-6 fill-slate-900 ml-1" />}
                </button>

                <div className="flex-1 min-w-0">
                  <span className="text-[10px] font-mono text-emerald-400 block uppercase font-bold">SYNTHESIZING ACTIVE EPISODE</span>
                  <h4 className="text-sm font-bold truncate">Episode 42: The 2026 AI Content Landscape</h4>
                  
                  {/* Waveform Animation */}
                  <div className="mt-2 flex items-center gap-1 h-6">
                    {[40, 70, 30, 90, 50, 100, 60, 80, 40, 90, 30, 70, 100, 50, 80, 40].map((height, i) => (
                      <span
                        key={i}
                        className={`w-1 rounded-full bg-emerald-400 transition-all duration-300 ${
                          isPlaying ? 'animate-pulse' : 'opacity-40'
                        }`}
                        style={{ height: isPlaying ? `${height}%` : '20%' }}
                      />
                    ))}
                  </div>
                </div>
              </div>

              {/* Audio Specifications */}
              <div className="grid grid-cols-3 gap-3 font-mono text-xs">
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-center">
                  <span className="text-[10px] text-slate-400 block">SAMPLING</span>
                  <span className="font-bold text-slate-800">24kHz HD</span>
                </div>
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-center">
                  <span className="text-[10px] text-slate-400 block">LATENCY</span>
                  <span className="font-bold text-emerald-700">1.2s Render</span>
                </div>
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-center">
                  <span className="text-[10px] text-slate-400 block">PODCAST RSS</span>
                  <span className="font-bold text-slate-800">Auto-Sync</span>
                </div>
              </div>

            </div>

            {/* Right: Voice Selector */}
            <div className="md:col-span-5 space-y-3">
              <label className="text-xs font-mono font-bold text-slate-700 uppercase block">
                SELECT VOICE MODEL
              </label>

              {voices.map((v) => (
                <button
                  key={v.id}
                  onClick={() => setSelectedVoice(v.id)}
                  className={`w-full p-3.5 rounded-2xl border text-left transition-all flex items-center justify-between cursor-pointer ${
                    selectedVoice === v.id
                      ? 'bg-emerald-50 border-emerald-500 text-slate-900 shadow-sm'
                      : 'bg-white border-slate-200 text-slate-600 hover:border-slate-300'
                  }`}
                >
                  <div>
                    <h5 className="text-xs font-bold text-slate-900">{v.name}</h5>
                    <span className="text-[10px] text-slate-500 font-mono">{v.style}</span>
                  </div>
                  {selectedVoice === v.id && (
                    <div className="w-5 h-5 rounded-full bg-emerald-600 text-white flex items-center justify-center text-xs font-bold">
                      ✓
                    </div>
                  )}
                </button>
              ))}
            </div>

          </div>

        </div>

      </div>
    </section>
  );
};
