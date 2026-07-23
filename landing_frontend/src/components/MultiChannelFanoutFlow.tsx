import React, { useState, useRef } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  CheckCircle2,
  Zap,
  Globe,
  Radio,
  Share2,
  MessageSquare,
  Sparkles,
  Volume2,
  VolumeX,
  RotateCcw,
  ArrowRight,
  ExternalLink,
  Layers,
  Cpu,
  X,
  Play,
  Pause,
  FileText,
  BarChart3,
  TrendingUp,
} from 'lucide-react';

interface Channel {
  id: string;
  name: string;
  type: string;
  icon: React.ComponentType<{ className?: string }>;
  color: string;
  badge: string;
  previewTitle: string;
  previewSubtitle: string;
  metrics: string;
  link: string;
  sampleContent: {
    hero: string;
    body: string;
    tags: string[];
    stat: string;
  };
}

const CHANNELS: Channel[] = [
  {
    id: 'blog',
    name: 'WordPress / Web Blog',
    type: 'SEO Editorial Article',
    icon: Globe,
    color: 'emerald',
    badge: 'SEO Score: 98/100',
    previewTitle: 'Scaling Autonomous B2B Content Operations in 2026',
    previewSubtitle: '1,420 Words • Grounded Google Citations • JSON-LD Schema',
    metrics: 'Rank Potential: Top 3',
    link: 'mycompany.com/blog/scaling-autonomous-ops',
    sampleContent: {
      hero: 'Google Live Search Grounded Article',
      body: 'As organizational workloads shift toward autonomous AI orchestration, executive leaders must restructure their editorial pipelines to combine automated deep search grounding with instant audio and social fanout...',
      tags: ['B2B SaaS', 'AI Orchestration', '2026 Trends'],
      stat: 'Indexed in 1.2 seconds',
    },
  },
  {
    id: 'podcast',
    name: 'Spotify & Apple RSS',
    type: 'Neural HD Audio Episode',
    icon: Radio,
    color: 'teal',
    badge: '24kHz HD Audio',
    previewTitle: 'Episode 42: The 2-Minute Content Workflow',
    previewSubtitle: '3m 40s • Dual Host Conversation • Gemini 2.5 TTS Synthesized',
    metrics: 'RSS Sync: Active',
    link: 'feed.podcast.com/ep42-scaling-ops.mp3',
    sampleContent: {
      hero: 'Neural Dual-Host Conversational Audio',
      body: '[Host A]: "Welcome back! Today we are discussing how team leaders cut 15 hours of manual writing per week." \n[Host B]: "That is right—by routing voice briefs straight from WhatsApp to RSS feeds in 60 seconds."',
      tags: ['24kHz WAV', 'Dual Speaker', 'Auto-RSS'],
      stat: 'Bitrate: 320 kbps HD',
    },
  },
  {
    id: 'linkedin',
    name: 'LinkedIn Professional',
    type: 'PDF Carousel Document',
    icon: Share2,
    color: 'blue',
    badge: '6-Slide Document',
    previewTitle: '5 Ways Agentic AI Halves Marketing Overhead',
    previewSubtitle: 'Auto-formatted Vector Carousel • High-Conversion Hook',
    metrics: 'Est. Reach: 12.4k',
    link: 'linkedin.com/posts/carousel-agentic-ops',
    sampleContent: {
      hero: 'Visual 6-Slide Executive Deck',
      body: 'Slide 1: Why 82% of Content Teams are Bottlenecked\nSlide 2: The WhatsApp-to-Fanout Architecture\nSlide 3: Real ROI Metrics & Time Savings',
      tags: ['PDF Download', 'B2B Growth', 'Infographic'],
      stat: 'High Click-Through Rate',
    },
  },
  {
    id: 'twitter',
    name: 'X / Twitter Network',
    type: 'Viral Thread Format',
    icon: MessageSquare,
    color: 'slate',
    badge: '5-Tweet Hook Thread',
    previewTitle: '1/5 Most founders burn 15 hrs/wk on content. Here is the fix...',
    previewSubtitle: 'Platform Native Format • Auto-Threaded with Rich Images',
    metrics: 'Viral Score: High',
    link: 'x.com/founder/status/189230491',
    sampleContent: {
      hero: 'Optimized 5-Part Viral Thread',
      body: '1/5 Most founders burn 15 hrs/wk on content creation.\n\n2/5 Instead of drafting from scratch, they record a 30s WhatsApp voice note.\n\n3/5 The agent parses, grounds SEO, records HD audio, & posts everywhere.',
      tags: ['Auto-Thread', 'Growth Hacking', 'X API v2'],
      stat: 'Optimized for Engagement',
    },
  },
];

const STAGES = [
  { id: 1, name: '1. WhatsApp Brief Ingestion', desc: 'Voice/Text parsed' },
  { id: 2, name: '2. Grounding & Synthesis', desc: 'Gemini 2.5 + Web Search' },
  { id: 3, name: '3. Multi-Format Adaptation', desc: 'Article, Audio, Slides, Thread' },
  { id: 4, name: '4. Fanout Dispatch', desc: '4 Channels Live' },
];

export const MultiChannelFanoutFlow: React.FC = () => {
  const [status, setStatus] = useState<'idle' | 'transmitting' | 'published'>('idle');
  const [activeStage, setActiveStage] = useState<number>(0);
  const [audioEnabled, setAudioEnabled] = useState<boolean>(true);
  const [executionTime, setExecutionTime] = useState<string>('0.00s');
  const [selectedChannel, setSelectedChannel] = useState<Channel | null>(null);
  const [isPlayingAudio, setIsPlayingAudio] = useState<boolean>(false);
  const audioCtxRef = useRef<AudioContext | null>(null);

  // Play synthetic audio chime effect on publish
  const playPublishChime = () => {
    if (!audioEnabled) return;
    try {
      const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (!audioCtxRef.current) {
        audioCtxRef.current = new AudioCtx();
      }
      const ctx = audioCtxRef.current;
      if (ctx.state === 'suspended') {
        ctx.resume();
      }

      const now = ctx.currentTime;
      // Futuristic ascending chime (E5 -> G#5 -> B5 -> E6 -> G#6)
      const frequencies = [659.25, 830.61, 987.77, 1318.51, 1661.22];
      frequencies.forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(freq, now + idx * 0.07);

        gain.gain.setValueAtTime(0, now + idx * 0.07);
        gain.gain.linearRampToValueAtTime(0.15, now + idx * 0.07 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.07 + 0.45);

        osc.connect(gain);
        gain.connect(ctx.destination);

        osc.start(now + idx * 0.07);
        osc.stop(now + idx * 0.07 + 0.5);
      });
    } catch {
      // Ignore audio context errors
    }
  };

  const triggerFanout = () => {
    if (status === 'transmitting') return;
    setStatus('transmitting');
    setActiveStage(1);

    const startTime = performance.now();

    // Step through the pipeline stages
    setTimeout(() => setActiveStage(2), 500);
    setTimeout(() => setActiveStage(3), 1100);
    setTimeout(() => {
      setActiveStage(4);
      setStatus('published');
      const elapsed = ((performance.now() - startTime) / 1000).toFixed(2);
      setExecutionTime(`${elapsed}s`);
      playPublishChime();
    }, 1800);
  };

  const handleReset = () => {
    setStatus('idle');
    setActiveStage(0);
    setExecutionTime('0.00s');
    setSelectedChannel(null);
  };

  return (
    <section id="fanout-flow" className="py-24 bg-slate-950 text-white relative overflow-hidden">
      {/* Background Micro Grid and High-Tech Radial Glows */}
      <div className="absolute inset-0 bg-[linear-gradient(to_right,#ffffff0a_1px,transparent_1px),linear-gradient(to_bottom,#ffffff0a_1px,transparent_1px)] bg-[size:2.5rem_2.5rem] pointer-events-none" />

      {/* Top Emerald Neon Glow */}
      <div className="absolute -top-40 left-1/2 -translate-x-1/2 w-[1000px] h-[500px] bg-emerald-500/15 blur-[160px] rounded-full pointer-events-none" />
      <div className="absolute bottom-0 right-0 w-[600px] h-[600px] bg-teal-500/10 blur-[150px] rounded-full pointer-events-none" />

      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">
        
        {/* Header Section */}
        <div className="text-center max-w-3xl mx-auto mb-12">
          <motion.div
            initial={{ opacity: 0, y: -10 }}
            animate={{ opacity: 1, y: 0 }}
            className="inline-flex items-center gap-2 px-4 py-1.5 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 text-xs font-mono font-bold uppercase tracking-widest mb-4 shadow-lg shadow-emerald-500/10"
          >
            <Sparkles className="w-3.5 h-3.5 text-emerald-400 animate-spin" />
            <span>Real-Time Fanout Simulator</span>
          </motion.div>

          <h2 className="text-3xl sm:text-5xl font-black tracking-tight text-white leading-tight">
            1-Click Multi-Channel <br className="hidden sm:inline" />
            <span className="text-transparent bg-clip-text bg-gradient-to-r from-emerald-400 via-teal-300 to-cyan-400">
              Particle Fanout Flow
            </span>
          </h2>

          <p className="mt-4 text-sm sm:text-base text-slate-300">
            Click <span className="text-emerald-400 font-bold">"APPROVE & DISPATCH"</span> to watch automated energy beams carry your WhatsApp brief into 4 live formatted media channels in under 2 seconds.
          </p>
        </div>

        {/* 4-Stage Pipeline Progress Tracker Bar */}
        <div className="max-w-5xl mx-auto mb-10 bg-slate-900/80 border border-slate-800 backdrop-blur-xl rounded-2xl p-4 sm:p-5 shadow-2xl font-mono text-xs">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {STAGES.map((stage) => {
              const isPassed = activeStage >= stage.id;
              const isCurrent = activeStage === stage.id && status === 'transmitting';

              return (
                <div
                  key={stage.id}
                  className={`p-3 rounded-xl border transition-all duration-300 relative overflow-hidden ${
                    isPassed
                      ? 'bg-emerald-950/60 border-emerald-500/40 text-emerald-300'
                      : isCurrent
                      ? 'bg-amber-950/60 border-amber-500/50 text-amber-300 animate-pulse'
                      : 'bg-slate-900 border-slate-800 text-slate-500'
                  }`}
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="font-bold uppercase text-[10px] tracking-wider">{stage.name}</span>
                    {isPassed ? (
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 stroke-[2.5]" />
                    ) : (
                      <span className="w-2 h-2 rounded-full bg-slate-700" />
                    )}
                  </div>
                  <span className="text-[10px] text-slate-400 block font-sans">{stage.desc}</span>

                  {/* Progress fill bar */}
                  {isPassed && (
                    <motion.div
                      initial={{ width: 0 }}
                      animate={{ width: '100%' }}
                      transition={{ duration: 0.4 }}
                      className="absolute bottom-0 left-0 h-0.5 bg-emerald-400"
                    />
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Control Status Bar */}
        <div className="max-w-5xl mx-auto mb-6 flex flex-wrap items-center justify-between gap-4 font-mono text-xs px-2">
          <div className="flex items-center gap-3">
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-400 animate-ping" />
            <span className="text-slate-400 uppercase font-bold">PIPELINE LATENCY:</span>
            <span className="font-extrabold text-emerald-400">{executionTime}</span>
          </div>

          <div className="flex items-center gap-3">
            <button
              onClick={() => setAudioEnabled(!audioEnabled)}
              className="px-3 py-1.5 rounded-xl bg-slate-900 border border-slate-800 hover:border-emerald-500/50 text-slate-300 hover:text-emerald-400 transition-colors cursor-pointer flex items-center gap-2"
            >
              {audioEnabled ? <Volume2 className="w-3.5 h-3.5 text-emerald-400" /> : <VolumeX className="w-3.5 h-3.5 text-slate-500" />}
              <span className="text-[10px] font-bold">{audioEnabled ? 'Sound ON' : 'Muted'}</span>
            </button>
          </div>
        </div>

        {/* MAIN INTERACTIVE CANVAS CONTAINER */}
        <div className="max-w-5xl mx-auto rounded-3xl bg-slate-900/90 border border-slate-800 p-6 sm:p-10 shadow-2xl relative overflow-hidden backdrop-blur-2xl">
          
          {/* Animated Laser Beams SVG */}
          <svg className="absolute inset-0 w-full h-full pointer-events-none z-0 hidden lg:block" xmlns="http://www.w3.org/2000/svg">
            <defs>
              <linearGradient id="laser-glow" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#10B981" stopOpacity="0.9" />
                <stop offset="100%" stopColor="#14B8A6" stopOpacity="0.3" />
              </linearGradient>
              <filter id="neon-glow" x="-30%" y="-30%" width="160%" height="160%">
                <feGaussianBlur stdDeviation="4" result="blur" />
                <feComposite in="SourceGraphic" in2="blur" operator="over" />
              </filter>
            </defs>

            {/* Diagonal Guide Circuit Lines */}
            <line x1="50%" y1="42%" x2="25%" y2="18%" stroke="#334155" strokeWidth="2" strokeDasharray="6 6" />
            <line x1="50%" y1="42%" x2="75%" y2="18%" stroke="#334155" strokeWidth="2" strokeDasharray="6 6" />
            <line x1="50%" y1="42%" x2="25%" y2="82%" stroke="#334155" strokeWidth="2" strokeDasharray="6 6" />
            <line x1="50%" y1="42%" x2="75%" y2="82%" stroke="#334155" strokeWidth="2" strokeDasharray="6 6" />

            {/* Active Travelling Energy Particles */}
            {status === 'transmitting' && (
              <>
                <circle cx="50%" cy="42%" r="8" fill="#10B981" filter="url(#neon-glow)">
                  <animate attributeName="cx" values="50%;25%" dur="0.6s" repeatCount="indefinite" />
                  <animate attributeName="cy" values="42%;18%" dur="0.6s" repeatCount="indefinite" />
                </circle>
                <circle cx="50%" cy="42%" r="8" fill="#14B8A6" filter="url(#neon-glow)">
                  <animate attributeName="cx" values="50%;75%" dur="0.6s" repeatCount="indefinite" />
                  <animate attributeName="cy" values="42%;18%" dur="0.6s" repeatCount="indefinite" />
                </circle>
                <circle cx="50%" cy="42%" r="8" fill="#3B82F6" filter="url(#neon-glow)">
                  <animate attributeName="cx" values="50%;25%" dur="0.6s" repeatCount="indefinite" />
                  <animate attributeName="cy" values="42%;82%" dur="0.6s" repeatCount="indefinite" />
                </circle>
                <circle cx="50%" cy="42%" r="8" fill="#64748B" filter="url(#neon-glow)">
                  <animate attributeName="cx" values="50%;75%" dur="0.6s" repeatCount="indefinite" />
                  <animate attributeName="cy" values="42%;82%" dur="0.6s" repeatCount="indefinite" />
                </circle>
              </>
            )}
          </svg>

          {/* Central WhatsApp Trigger Gateway */}
          <div className="relative z-10 flex flex-col items-center justify-center mb-12">
            <motion.div
              whileHover={{ scale: 1.02 }}
              className={`p-6 sm:p-8 rounded-3xl border text-center max-w-lg w-full shadow-2xl relative transition-all duration-500 ${
                status === 'published'
                  ? 'bg-slate-900 border-emerald-400 shadow-emerald-500/20 ring-2 ring-emerald-500/30'
                  : status === 'transmitting'
                  ? 'bg-slate-900 border-amber-400 shadow-amber-500/30 ring-2 ring-amber-400/40'
                  : 'bg-slate-900/90 border-emerald-500/60 shadow-emerald-500/10'
              }`}
            >
              {/* Outer pulsing glow halo */}
              <div className="absolute -inset-1 rounded-[2.5rem] bg-gradient-to-r from-emerald-500/20 via-teal-500/20 to-cyan-500/20 blur-xl pointer-events-none animate-pulse" />

              <div className="relative z-10">
                {/* Node Icon */}
                <div className="w-16 h-16 rounded-2xl bg-emerald-500 text-slate-950 flex items-center justify-center font-black mx-auto mb-4 shadow-xl shadow-emerald-500/30">
                  <MessageSquare className="w-8 h-8 fill-slate-950" />
                </div>

                <span className="text-[10px] font-mono text-emerald-400 font-bold uppercase tracking-widest block mb-1">
                  WHATSAPP APPROVAL NODE #2841
                </span>

                <h3 className="text-xl sm:text-2xl font-black text-white tracking-tight">
                  Brief: "Scaling B2B Content Operations"
                </h3>

                <p className="text-xs text-slate-300 mt-2 font-sans max-w-sm mx-auto">
                  32s Voice Note parsed • 2026 Grounding Verified • Audio Synthesized
                </p>

                {/* Animated Audio Frequency Equalizer Bar (Visible during transmit) */}
                {status === 'transmitting' && (
                  <div className="mt-4 flex items-center justify-center gap-1 h-8">
                    {[40, 80, 50, 90, 60, 100, 70, 40, 85, 60].map((h, i) => (
                      <motion.div
                        key={i}
                        animate={{ height: ['20%', `${h}%`, '20%'] }}
                        transition={{ duration: 0.5, repeat: Infinity, delay: i * 0.05 }}
                        className="w-1 bg-emerald-400 rounded-full"
                      />
                    ))}
                  </div>
                )}

                {/* Main Action Trigger Button */}
                <div className="mt-6 flex flex-col sm:flex-row items-center justify-center gap-3">
                  {status === 'idle' && (
                    <button
                      onClick={triggerFanout}
                      className="w-full py-4 px-8 rounded-2xl bg-gradient-to-r from-emerald-500 to-teal-400 hover:from-emerald-400 hover:to-teal-300 text-slate-950 font-black text-sm uppercase tracking-wider shadow-2xl shadow-emerald-500/40 transition-all transform active:scale-95 cursor-pointer flex items-center justify-center gap-3 group"
                    >
                      <Zap className="w-5 h-5 fill-slate-950 group-hover:scale-125 transition-transform" />
                      <span>APPROVE & DISPATCH</span>
                      <ArrowRight className="w-5 h-5 group-hover:translate-x-1 transition-transform" />
                    </button>
                  )}

                  {status === 'transmitting' && (
                    <div className="w-full py-4 px-8 rounded-2xl bg-amber-400 text-slate-950 font-black text-sm uppercase tracking-wider flex items-center justify-center gap-3 shadow-xl shadow-amber-400/30">
                      <span className="w-4 h-4 rounded-full border-2 border-slate-950 border-t-transparent animate-spin" />
                      <span>FANNING OUT PARTICLES...</span>
                    </div>
                  )}

                  {status === 'published' && (
                    <div className="w-full flex flex-col sm:flex-row gap-2">
                      <div className="flex-1 py-3 px-4 rounded-xl bg-emerald-500 text-slate-950 font-black text-xs uppercase tracking-wider flex items-center justify-center gap-2 shadow-lg shadow-emerald-500/20">
                        <CheckCircle2 className="w-4 h-4 stroke-[3]" />
                        <span>Fanout Complete (4/4)</span>
                      </div>

                      <button
                        onClick={handleReset}
                        className="py-3 px-5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-mono font-bold transition-colors flex items-center justify-center gap-2 cursor-pointer border border-slate-700"
                      >
                        <RotateCcw className="w-3.5 h-3.5" />
                        <span>Reset</span>
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </motion.div>
          </div>

          {/* 4 FANOUT ENDPOINT DESTINATION CARDS */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6 relative z-10">
            {CHANNELS.map((chan, idx) => {
              const Icon = chan.icon;
              const isPublished = status === 'published';
              const isTransmitting = status === 'transmitting';

              return (
                <motion.div
                  key={chan.id}
                  initial={{ opacity: 0, y: 20 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.4, delay: idx * 0.1 }}
                  whileHover={{ y: -3 }}
                  className={`rounded-2xl border p-6 transition-all duration-500 relative overflow-hidden ${
                    isPublished
                      ? 'bg-slate-900 border-emerald-500 shadow-2xl shadow-emerald-500/20 ring-1 ring-emerald-500/40'
                      : isTransmitting
                      ? 'bg-slate-900/90 border-amber-400/80 shadow-lg animate-pulse'
                      : 'bg-slate-900/60 border-slate-800 text-slate-300 hover:border-slate-700'
                  }`}
                >
                  {/* Top Channel Header */}
                  <div className="flex items-center justify-between mb-4 border-b border-slate-800 pb-3">
                    <div className="flex items-center gap-3">
                      <div
                        className={`w-10 h-10 rounded-xl flex items-center justify-center font-bold shadow-md ${
                          isPublished
                            ? 'bg-emerald-500 text-slate-950'
                            : 'bg-slate-800 text-slate-300'
                        }`}
                      >
                        <Icon className="w-5 h-5" />
                      </div>
                      <div>
                        <h4 className="text-sm font-bold text-white">{chan.name}</h4>
                        <span className="text-[10px] text-slate-400 font-mono block">{chan.type}</span>
                      </div>
                    </div>

                    <span
                      className={`px-3 py-1 rounded-full font-mono text-[10px] font-bold ${
                        isPublished
                          ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 flex items-center gap-1.5'
                          : isTransmitting
                          ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                          : 'bg-slate-800 text-slate-500'
                      }`}
                    >
                      {isPublished ? (
                        <>
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 stroke-[2.5]" />
                          <span>PUBLISHED</span>
                        </>
                      ) : isTransmitting ? (
                        'DISPATCHING...'
                      ) : (
                        'STANDBY'
                      )}
                    </span>
                  </div>

                  {/* Title and Subtitle Preview */}
                  <div className="space-y-1.5 mb-4">
                    <p className="text-xs font-bold text-slate-100 leading-snug">
                      "{chan.previewTitle}"
                    </p>
                    <p className="text-[11px] text-slate-400 leading-normal font-sans">
                      {chan.previewSubtitle}
                    </p>
                  </div>

                  {/* Footer Metrics & Interactive Inspect Button */}
                  <div className="pt-3 border-t border-slate-800 flex items-center justify-between text-[10px] font-mono">
                    <span className="font-bold text-emerald-400 bg-emerald-500/10 px-2.5 py-1 rounded-md border border-emerald-500/20">
                      {chan.badge}
                    </span>

                    {isPublished ? (
                      <button
                        onClick={() => setSelectedChannel(chan)}
                        className="px-3 py-1 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-300 border border-emerald-500/40 font-bold transition-all flex items-center gap-1 cursor-pointer"
                      >
                        <span>Inspect Asset</span>
                        <ExternalLink className="w-3 h-3" />
                      </button>
                    ) : (
                      <span className="text-slate-500 font-medium">{chan.metrics}</span>
                    )}
                  </div>
                </motion.div>
              );
            })}
          </div>

        </div>

        {/* BOTTOM ROI IMPACT METRICS BAR */}
        <div className="mt-12 max-w-5xl mx-auto grid grid-cols-2 md:grid-cols-4 gap-4 font-mono text-xs">
          <div className="p-4 rounded-2xl bg-slate-900/80 border border-slate-800 text-center">
            <span className="text-slate-400 text-[10px] uppercase font-bold block mb-1">MANUAL TIME SAVED</span>
            <span className="text-emerald-400 text-lg font-black">14.5 Hours/Wk</span>
          </div>

          <div className="p-4 rounded-2xl bg-slate-900/80 border border-slate-800 text-center">
            <span className="text-slate-400 text-[10px] uppercase font-bold block mb-1">SEO INDEX LATENCY</span>
            <span className="text-emerald-400 text-lg font-black">&lt; 2 Minutes</span>
          </div>

          <div className="p-4 rounded-2xl bg-slate-900/80 border border-slate-800 text-center">
            <span className="text-slate-400 text-[10px] uppercase font-bold block mb-1">AUDIO SYNTH RATE</span>
            <span className="text-teal-400 text-lg font-black">24kHz HD WAV</span>
          </div>

          <div className="p-4 rounded-2xl bg-slate-900/80 border border-slate-800 text-center">
            <span className="text-slate-400 text-[10px] uppercase font-bold block mb-1">PUBLISHING ACCURACY</span>
            <span className="text-emerald-400 text-lg font-black">100% Grounded</span>
          </div>
        </div>

      </div>

      {/* INTERACTIVE INSPECT ASSET MODAL */}
      <AnimatePresence>
        {selectedChannel && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/80 backdrop-blur-md">
            <motion.div
              initial={{ opacity: 0, scale: 0.95 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.95 }}
              className="bg-slate-900 border border-slate-700 rounded-3xl p-6 max-w-xl w-full shadow-2xl relative text-white"
            >
              <button
                onClick={() => setSelectedChannel(null)}
                className="absolute top-5 right-5 p-2 rounded-full bg-slate-800 hover:bg-slate-700 text-slate-400 hover:text-white transition-colors cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>

              <div className="flex items-center gap-3 mb-4">
                <div className="w-10 h-10 rounded-xl bg-emerald-500 text-slate-950 flex items-center justify-center font-bold">
                  {React.createElement(selectedChannel.icon, { className: 'w-5 h-5' })}
                </div>
                <div>
                  <h3 className="text-lg font-bold text-white">{selectedChannel.name}</h3>
                  <span className="text-xs font-mono text-emerald-400">{selectedChannel.type}</span>
                </div>
              </div>

              <div className="p-4 rounded-2xl bg-slate-950 border border-slate-800 space-y-3 font-sans text-xs mb-4">
                <div className="flex justify-between font-mono text-[10px] text-slate-400 border-b border-slate-800 pb-2">
                  <span>FORMAT SPEC: {selectedChannel.sampleContent.hero}</span>
                  <span className="text-emerald-400 font-bold">{selectedChannel.sampleContent.stat}</span>
                </div>

                <p className="text-slate-300 leading-relaxed whitespace-pre-line font-mono text-[11px]">
                  {selectedChannel.sampleContent.body}
                </p>

                <div className="flex flex-wrap gap-2 pt-2">
                  {selectedChannel.sampleContent.tags.map((tag, i) => (
                    <span key={i} className="px-2.5 py-1 rounded-md bg-slate-800 text-slate-300 font-mono text-[10px]">
                      #{tag}
                    </span>
                  ))}
                </div>
              </div>

              <div className="flex items-center justify-between text-xs font-mono">
                <span className="text-slate-400 truncate max-w-xs">{selectedChannel.link}</span>
                <button
                  onClick={() => setSelectedChannel(null)}
                  className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold cursor-pointer transition-colors"
                >
                  Close Preview
                </button>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>
    </section>
  );
};
