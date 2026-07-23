import React, { useState, useRef } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  MessageSquare,
  Send,
  CheckCircle2,
  RefreshCw,
  Zap,
  Sparkles,
  Globe,
  Radio,
  Share2,
  Volume2,
  VolumeX,
  ExternalLink,
  ArrowRight,
  X,
  Play,
  Pause,
  Layers,
  BarChart3,
  Check,
} from 'lucide-react';

interface ChatMessage {
  id: string;
  sender: 'bot' | 'user';
  text: string;
  time: string;
  isApprovalCard?: boolean;
}

interface Channel {
  id: string;
  name: string;
  type: string;
  icon: React.ComponentType<{ className?: string }>;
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
    badge: 'SEO Score: 98/100',
    previewTitle: 'Scaling Autonomous B2B Operations in 2026',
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

export const LiveWhatsappSimulator: React.FC = () => {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: '1',
      sender: 'bot',
      text: "⚡ GOOD MORNING! Today's Content Brief #2841 is ready for your review:\n\nArticle: 'Scaling Autonomous B2B Operations in 2026'\nSEO Score: 98/100\nFormats: Long-form Blog, 3m Audio Podcast, LinkedIn Carousel & X Thread.\n\nReply 'APPROVE' to publish across all 4 channels, or type requested changes.",
      time: '08:00 AM',
      isApprovalCard: true,
    },
  ]);

  const [input, setInput] = useState('');
  const [isBotThinking, setIsBotThinking] = useState(false);
  const [fanoutStatus, setFanoutStatus] = useState<'idle' | 'transmitting' | 'published'>('idle');
  const [executionTime, setExecutionTime] = useState<string>('0.00s');
  const [selectedChannel, setSelectedChannel] = useState<Channel | null>(null);
  const [audioEnabled, setAudioEnabled] = useState<boolean>(true);
  const audioCtxRef = useRef<AudioContext | null>(null);

  // Play synthetic chime sound effect on fanout complete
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

  const handleSendMessage = (textToSend?: string) => {
    const messageText = textToSend || input;
    if (!messageText.trim()) return;

    const userMsg: ChatMessage = {
      id: Date.now().toString(),
      sender: 'user',
      text: messageText,
      time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
    };

    setMessages((prev) => [...prev, userMsg]);
    if (!textToSend) setInput('');
    setIsBotThinking(true);

    const isApproval = messageText.toUpperCase().includes('APPROVE');

    if (isApproval) {
      setFanoutStatus('transmitting');
      const startTime = performance.now();

      setTimeout(() => {
        setIsBotThinking(false);
        setFanoutStatus('published');
        const elapsed = ((performance.now() - startTime) / 1000).toFixed(2);
        setExecutionTime(`${elapsed}s`);
        playPublishChime();

        const botReply: ChatMessage = {
          id: (Date.now() + 1).toString(),
          sender: 'bot',
          text: "🚀 APPROVED & DISPATCHED! Particle flow completed in under 2s:\n\n1. Blog: Published (SEO 98/100)\n2. Spotify Podcast: 24kHz Audio Synced\n3. LinkedIn: 6-Slide Carousel Live\n4. X Thread: Posted!",
          time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        };

        setMessages((prev) => [...prev, botReply]);
      }, 1200);
    } else {
      setTimeout(() => {
        setIsBotThinking(false);
        let replyText = '';

        if (messageText.toUpperCase().includes('REJECT')) {
          replyText = "Got it! Brief rejected. Researching alternative high-intent topics for tomorrow's 8:00 AM dispatch.";
          setFanoutStatus('idle');
        } else {
          replyText = `Understood! Applying your guidance: "${messageText}". Re-rendering updated draft and syncing preview now...`;
        }

        const botReply: ChatMessage = {
          id: (Date.now() + 1).toString(),
          sender: 'bot',
          text: replyText,
          time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        };

        setMessages((prev) => [...prev, botReply]);
      }, 1000);
    }
  };

  const handleReset = () => {
    setMessages([
      {
        id: '1',
        sender: 'bot',
        text: "⚡ GOOD MORNING! Today's Content Brief #2841 is ready for your review:\n\nArticle: 'Scaling Autonomous B2B Operations in 2026'\nSEO Score: 98/100\nFormats: Long-form Blog, 3m Audio Podcast, LinkedIn Carousel & X Thread.\n\nReply 'APPROVE' to publish across all 4 channels, or type requested changes.",
        time: '08:00 AM',
        isApprovalCard: true,
      },
    ]);
    setFanoutStatus('idle');
    setExecutionTime('0.00s');
    setSelectedChannel(null);
  };

  return (
    <section id="simulator" className="py-24 bg-[#FAFAF8] text-slate-900 border-b border-slate-200 relative overflow-hidden">
      {/* Micro Grid Background Pattern */}
      <div className="absolute inset-0 bg-[linear-gradient(to_right,#0000000a_1px,transparent_1px),linear-gradient(to_bottom,#0000000a_1px,transparent_1px)] bg-[size:3rem_3rem] pointer-events-none" />

      {/* Emerald Ambient Radial Glow */}
      <div className="absolute top-1/3 left-1/2 -translate-x-1/2 w-[900px] h-[500px] bg-emerald-500/10 blur-[150px] rounded-full pointer-events-none" />

      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10">
        
        {/* Header */}
        <div className="text-center max-w-3xl mx-auto mb-16">
          <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-emerald-100 border border-emerald-300 text-emerald-900 text-xs font-mono font-bold uppercase tracking-wider mb-4 shadow-sm">
            <Zap className="w-3.5 h-3.5 text-emerald-700 animate-bounce" />
            <span>Unified Live Operational Sandbox</span>
          </div>
          <h2 className="text-3xl sm:text-5xl font-black tracking-tight text-slate-900">
            WhatsApp Simulator & Multi-Channel Fanout
          </h2>
          <p className="mt-4 text-base sm:text-lg text-slate-600">
            Click <span className="font-bold text-emerald-700">"APPROVE"</span> inside the WhatsApp simulator to watch real-time particle beams fan out across 4 live formatted media channels.
          </p>
        </div>

        {/* UNIFIED SIDE-BY-SIDE INTERACTIVE CONTAINER */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
          
          {/* LEFT COLUMN: WhatsApp Phone Device Simulator (Col 5) */}
          <div className="lg:col-span-5 space-y-4">
            <div className="rounded-[2.5rem] bg-slate-900 p-4 shadow-2xl border-4 border-slate-800 relative">
              
              {/* Phone Header */}
              <div className="flex items-center justify-between bg-[#075E54] text-white p-3.5 rounded-t-[1.8rem]">
                <div className="flex items-center gap-3">
                  <div className="w-9 h-9 rounded-full bg-white text-[#075E54] font-black flex items-center justify-center shadow text-sm">
                    P
                  </div>
                  <div>
                    <h4 className="text-xs font-bold text-white">Podgen Agent Node</h4>
                    <p className="text-[10px] text-emerald-100 flex items-center gap-1">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-300 animate-pulse" />
                      Online • Autonomous Ops
                    </p>
                  </div>
                </div>

                <button
                  onClick={handleReset}
                  className="text-emerald-100 hover:text-white p-2 rounded-lg bg-emerald-800/40 hover:bg-emerald-800/80 transition-colors text-xs font-mono flex items-center gap-1 cursor-pointer"
                  title="Reset Conversation"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  <span>Reset</span>
                </button>
              </div>

              {/* WhatsApp Chat Body */}
              <div className="bg-[#E5DDD5] p-4 h-[380px] overflow-y-auto space-y-3 text-xs font-sans border-x border-slate-300">
                {messages.map((m) => (
                  <div
                    key={m.id}
                    className={`flex ${m.sender === 'user' ? 'justify-end' : 'justify-start'}`}
                  >
                    <div
                      className={`max-w-[88%] rounded-2xl p-3 shadow-sm ${
                        m.sender === 'user'
                          ? 'bg-[#DCF8C6] text-slate-900 rounded-tr-none border border-emerald-200'
                          : 'bg-white text-slate-800 rounded-tl-none border border-slate-200'
                      }`}
                    >
                      <p className="whitespace-pre-wrap leading-relaxed">{m.text}</p>

                      {/* In-chat trigger button for 1-click convenience */}
                      {m.isApprovalCard && fanoutStatus === 'idle' && (
                        <button
                          onClick={() => handleSendMessage('APPROVE')}
                          className="mt-3 w-full py-2.5 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs uppercase tracking-wider flex items-center justify-center gap-2 shadow transition-all cursor-pointer"
                        >
                          <Zap className="w-3.5 h-3.5 fill-white" />
                          <span>Click to Approve Brief</span>
                        </button>
                      )}

                      <span className="text-[9px] text-slate-400 block text-right mt-1 font-mono">
                        {m.time} {m.sender === 'user' && '✓✓'}
                      </span>
                    </div>
                  </div>
                ))}

                {isBotThinking && (
                  <div className="flex justify-start">
                    <div className="bg-white rounded-2xl p-3 text-slate-600 font-mono text-xs flex items-center gap-2 border border-slate-200 shadow-sm">
                      <span className="w-2 h-2 rounded-full bg-emerald-600 animate-bounce" />
                      <span>Dispatching particles to channels...</span>
                    </div>
                  </div>
                )}
              </div>

              {/* Chat Input Field */}
              <div className="bg-slate-100 p-3 rounded-b-[1.8rem] flex items-center gap-2 border-t border-slate-200">
                <input
                  type="text"
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && handleSendMessage()}
                  placeholder="Type 'APPROVE' or instructions..."
                  className="flex-1 bg-white border border-slate-300 rounded-xl px-4 py-2.5 text-xs text-slate-900 focus:outline-none focus:border-emerald-600 font-mono"
                />
                <button
                  onClick={() => handleSendMessage()}
                  className="w-10 h-10 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white flex items-center justify-center shadow transition-all cursor-pointer shrink-0"
                >
                  <Send className="w-4 h-4 fill-white" />
                </button>
              </div>

            </div>

            {/* Quick Action Test Buttons */}
            <div className="bg-white p-4 rounded-2xl border border-slate-200 shadow-sm flex flex-wrap items-center justify-between gap-2 text-xs font-mono">
              <span className="text-slate-500 font-bold">Quick Actions:</span>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => handleSendMessage('APPROVE')}
                  className="px-3 py-1.5 rounded-lg bg-emerald-100 text-emerald-900 border border-emerald-300 hover:bg-emerald-200 font-bold cursor-pointer transition-colors"
                >
                  "APPROVE"
                </button>
                <button
                  onClick={() => handleSendMessage('Make tone technical')}
                  className="px-3 py-1.5 rounded-lg bg-slate-100 text-slate-800 border border-slate-300 hover:bg-slate-200 cursor-pointer transition-colors"
                >
                  "Technical"
                </button>
                <button
                  onClick={() => handleSendMessage('REJECT')}
                  className="px-3 py-1.5 rounded-lg bg-rose-100 text-rose-800 border border-rose-200 hover:bg-rose-200 cursor-pointer transition-colors"
                >
                  "REJECT"
                </button>
              </div>
            </div>
          </div>

          {/* RIGHT COLUMN: Interactive Multi-Channel Fanout Pipeline Canvas (Col 7) */}
          <div className="lg:col-span-7 space-y-4">
            
            {/* Top Pipeline Latency & Audio Header Bar */}
            <div className="bg-white border border-slate-200 rounded-2xl p-4 shadow-sm flex flex-wrap items-center justify-between gap-4 font-mono text-xs">
              <div className="flex items-center gap-3">
                <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-ping" />
                <span className="font-bold text-slate-800 uppercase">FANOUT STATUS:</span>
                <span
                  className={`px-3 py-1 rounded-full font-bold text-[11px] ${
                    fanoutStatus === 'published'
                      ? 'bg-emerald-100 text-emerald-900 border border-emerald-300'
                      : fanoutStatus === 'transmitting'
                      ? 'bg-amber-100 text-amber-900 border border-amber-300 animate-pulse'
                      : 'bg-slate-100 text-slate-600'
                  }`}
                >
                  {fanoutStatus === 'published'
                    ? '⚡ 4/4 CHANNELS PUBLISHED'
                    : fanoutStatus === 'transmitting'
                    ? '🛰️ FANNING OUT PARTICLES...'
                    : 'AWAITING APPROVAL'}
                </span>
              </div>

              <div className="flex items-center gap-4 text-slate-600">
                <div>
                  <span>DISPATCH LATENCY: </span>
                  <span className="font-bold text-emerald-700">{executionTime}</span>
                </div>

                <button
                  onClick={() => setAudioEnabled(!audioEnabled)}
                  className="p-2 rounded-xl bg-slate-50 border border-slate-200 hover:border-emerald-400 text-slate-700 hover:text-emerald-700 transition-colors cursor-pointer flex items-center gap-1.5"
                  title="Toggle Audio Feedback"
                >
                  {audioEnabled ? <Volume2 className="w-4 h-4 text-emerald-600" /> : <VolumeX className="w-4 h-4 text-slate-400" />}
                  <span className="text-[10px] font-bold">{audioEnabled ? 'Sound ON' : 'Muted'}</span>
                </button>
              </div>
            </div>

            {/* 4 Fanout Endpoint Cards Grid */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 relative">
              {CHANNELS.map((chan, idx) => {
                const Icon = chan.icon;
                const isPublished = fanoutStatus === 'published';
                const isTransmitting = fanoutStatus === 'transmitting';

                return (
                  <motion.div
                    key={chan.id}
                    initial={{ opacity: 0, y: 15 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.3, delay: idx * 0.08 }}
                    whileHover={{ y: -2 }}
                    className={`rounded-2xl border p-5 transition-all duration-500 relative overflow-hidden bg-white ${
                      isPublished
                        ? 'border-emerald-500 shadow-xl shadow-emerald-500/10 ring-2 ring-emerald-500/20'
                        : isTransmitting
                        ? 'border-amber-400 shadow-md animate-pulse'
                        : 'border-slate-200 text-slate-800'
                    }`}
                  >
                    {/* Top Status Header */}
                    <div className="flex items-center justify-between mb-3 border-b border-slate-100 pb-3">
                      <div className="flex items-center gap-2.5">
                        <div
                          className={`w-9 h-9 rounded-xl flex items-center justify-center font-bold shadow-sm ${
                            isPublished
                              ? 'bg-emerald-600 text-white'
                              : 'bg-slate-100 text-slate-700'
                          }`}
                        >
                          <Icon className="w-4 h-4" />
                        </div>
                        <div>
                          <h4 className="text-xs font-bold text-slate-900">{chan.name}</h4>
                          <span className="text-[10px] text-slate-500 font-mono block">{chan.type}</span>
                        </div>
                      </div>

                      <span
                        className={`px-2.5 py-1 rounded-full font-mono text-[10px] font-bold ${
                          isPublished
                            ? 'bg-emerald-100 text-emerald-800 border border-emerald-300 flex items-center gap-1'
                            : isTransmitting
                            ? 'bg-amber-100 text-amber-800'
                            : 'bg-slate-100 text-slate-500'
                        }`}
                      >
                        {isPublished ? (
                          <>
                            <CheckCircle2 className="w-3 h-3 text-emerald-600 stroke-[3]" />
                            <span>PUBLISHED</span>
                          </>
                        ) : isTransmitting ? (
                          'DISPATCHING...'
                        ) : (
                          'STANDBY'
                        )}
                      </span>
                    </div>

                    {/* Card Content Preview */}
                    <div className="space-y-1.5 min-h-[50px]">
                      <p className="text-xs font-bold text-slate-900 leading-snug">
                        "{chan.previewTitle}"
                      </p>
                      <p className="text-[11px] text-slate-500 leading-normal font-sans">
                        {chan.previewSubtitle}
                      </p>
                    </div>

                    {/* Footer Metrics & Inspect Button */}
                    <div className="mt-4 pt-3 border-t border-slate-100 flex items-center justify-between text-[10px] font-mono">
                      <span className="font-bold text-emerald-800 bg-emerald-50 px-2.5 py-1 rounded-md border border-emerald-200">
                        {chan.badge}
                      </span>

                      {isPublished ? (
                        <button
                          onClick={() => setSelectedChannel(chan)}
                          className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold transition-all flex items-center gap-1 cursor-pointer shadow-sm"
                        >
                          <span>Inspect</span>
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

            {/* Bottom Real-time Operational Stats */}
            <div className="bg-white border border-slate-200 rounded-2xl p-4 shadow-sm grid grid-cols-2 sm:grid-cols-4 gap-3 text-center font-mono text-xs">
              <div>
                <span className="text-slate-400 text-[10px] block uppercase font-bold">MANUAL HOURS SAVED</span>
                <span className="text-emerald-700 font-extrabold text-sm">14.5 hrs/wk</span>
              </div>
              <div>
                <span className="text-slate-400 text-[10px] block uppercase font-bold">SEO GROUNDING</span>
                <span className="text-emerald-700 font-extrabold text-sm">100% Live Index</span>
              </div>
              <div>
                <span className="text-slate-400 text-[10px] block uppercase font-bold">AUDIO SYNTH</span>
                <span className="text-teal-700 font-extrabold text-sm">24kHz HD WAV</span>
              </div>
              <div>
                <span className="text-slate-400 text-[10px] block uppercase font-bold">DISPATCH SPEED</span>
                <span className="text-emerald-700 font-extrabold text-sm">&lt; 2 Seconds</span>
              </div>
            </div>

          </div>

        </div>

      </div>

      {/* INSPECT ASSET MODAL */}
      <AnimatePresence>
        {selectedChannel && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm">
            <motion.div
              initial={{ opacity: 0, scale: 0.95 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.95 }}
              className="bg-white border border-slate-200 rounded-3xl p-6 max-w-lg w-full shadow-2xl relative text-slate-900"
            >
              <button
                onClick={() => setSelectedChannel(null)}
                className="absolute top-5 right-5 p-2 rounded-full bg-slate-100 hover:bg-slate-200 text-slate-500 hover:text-slate-800 transition-colors cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>

              <div className="flex items-center gap-3 mb-4">
                <div className="w-10 h-10 rounded-xl bg-emerald-600 text-white flex items-center justify-center font-bold shadow">
                  {React.createElement(selectedChannel.icon, { className: 'w-5 h-5' })}
                </div>
                <div>
                  <h3 className="text-lg font-bold text-slate-900">{selectedChannel.name}</h3>
                  <span className="text-xs font-mono text-emerald-700">{selectedChannel.type}</span>
                </div>
              </div>

              <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 space-y-3 font-sans text-xs mb-4">
                <div className="flex justify-between font-mono text-[10px] text-slate-500 border-b border-slate-200 pb-2">
                  <span>FORMAT SPEC: {selectedChannel.sampleContent.hero}</span>
                  <span className="text-emerald-700 font-bold">{selectedChannel.sampleContent.stat}</span>
                </div>

                <p className="text-slate-700 leading-relaxed whitespace-pre-line font-mono text-[11px]">
                  {selectedChannel.sampleContent.body}
                </p>

                <div className="flex flex-wrap gap-2 pt-2">
                  {selectedChannel.sampleContent.tags.map((tag, i) => (
                    <span key={i} className="px-2.5 py-1 rounded-md bg-white border border-slate-200 text-slate-700 font-mono text-[10px]">
                      #{tag}
                    </span>
                  ))}
                </div>
              </div>

              <div className="flex items-center justify-between text-xs font-mono">
                <span className="text-slate-500 truncate max-w-[220px]">{selectedChannel.link}</span>
                <button
                  onClick={() => setSelectedChannel(null)}
                  className="px-4 py-2 rounded-xl bg-slate-900 text-white font-bold cursor-pointer hover:bg-slate-800 transition-colors"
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
