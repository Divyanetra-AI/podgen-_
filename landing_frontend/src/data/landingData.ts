import { MatrixRow, VoiceOption, ChannelPreview } from '../types';

export const matrixCapabilities = [
  {
    id: 'seo',
    title: 'SEO Editorial Desk',
    subtitle: 'Rank-Ready Long-Form Publishing',
    description: 'Autonomous research engine that drafts 1,500+ word articles grounded in live Google search data with automatic schema & internal links.',
    features: [
      'Grounded in real-time Web Search citations',
      'SEO score validation (95+ benchmark required)',
      'Schema markup (JSON-LD) for Google rich snippets',
      'Automatic internal linking to your existing pages',
    ],
    metrics: 'Top 3 Ranking Potential in 14 Days',
  },
  {
    id: 'audio',
    title: 'Neural Audio Desk',
    subtitle: 'Studio-Grade Multi-Voice Synthesizer',
    description: 'Instantly renders long-form articles into podcast episodes and narration with natural breath pauses and studio acoustics.',
    features: [
      'Powered by Gemini 2.5 Neural Audio models',
      'Human inflection & conversational pacing',
      'Automatic RSS podcast feed distribution',
      'Multi-voice host & co-host dialog option',
    ],
    metrics: '1.2 Second Generation Latency',
  },
  {
    id: 'social',
    title: 'Social Fan-out Desk',
    subtitle: 'Multi-Channel Engagement Formatting',
    description: 'Adapts each core article into native formats for LinkedIn, X/Twitter, and newsletters without copying and pasting.',
    features: [
      'LinkedIn PDF carousel auto-generation',
      'Viral hook-structured Twitter/X threads',
      'Substack & email digest summary blocks',
      'Image asset generation for visual posts',
    ],
    metrics: '4x Organic Social Reach',
  },
  {
    id: 'safety',
    title: 'Safety Double-Lock',
    subtitle: 'Human-in-the-Loop Safeguards',
    description: 'Guarantees that no unapproved or hallucinated content touches production without your explicit human sign-off on WhatsApp.',
    features: [
      '1-Click "APPROVE" or "REVISE" commands',
      'Cryptographic webhook verification',
      'Strict brand tone & taboo filter audits',
      'Isolated tenant memory vault security',
    ],
    metrics: '100% Approval Control',
  },
];

export const operationsWorkflow = [
  {
    step: '01',
    time: '08:00 AM',
    title: 'Autonomous Morning Briefing',
    description: 'Podgen crawls your industry, identifies high-intent keyword opportunities, and sends 3 researched topic proposals to WhatsApp.',
    action: '⚡ 3 Topic Briefs Ready: 1. Serverless Ops, 2. AI Cost Reduction, 3. Multi-Cloud Strategy. Reply 1, 2, or 3.',
  },
  {
    step: '02',
    time: '08:05 AM',
    title: 'Single Text Approval',
    description: 'Review the proposal on your phone during your morning routine. Reply with a single number or custom guidance.',
    action: 'You: "Option 1 but make it focused on B2B startups."',
  },
  {
    step: '03',
    time: '08:10 AM',
    title: 'Multi-Channel Autonomous Fanout',
    description: 'Podgen generates the full SEO article, synthesizes the audio podcast, formats LinkedIn carousels & tweets, and dispatches across all channels.',
    action: '🚀 Published! Article live on Blog, Podcast synced to Spotify, LinkedIn carousel scheduled.',
  },
];

export const securityFeatures = [
  {
    title: 'WhatsApp Webhook Signatures',
    description: 'Cryptographically verifies every inbound approval message via SHA-256 HMAC signatures.',
    badge: 'SHA-256 HMAC',
  },
  {
    title: 'Isolated Tenant Vaults',
    description: 'Your brand memory matrix and audience knowledge graph are stored in dedicated isolated sandboxes.',
    badge: 'Zero Bleed Guarantee',
  },
  {
    title: 'SOC2 & GDPR Standards',
    description: 'Strict adherence to data privacy regulations and enterprise security compliance frameworks.',
    badge: 'Enterprise Certified',
  },
  {
    title: 'Strict Human-in-the-Loop',
    description: 'No article, podcast, or social post can ever go live without explicit user approval.',
    badge: '100% Human Gatekeeper',
  },
];

export const MATRIX_DATA = [
  {
    id: 'quality',
    metric: 'Output Quality',
    humanTeam: { text: 'High Quality', status: 'good' },
    genericAi: { text: 'Variable / Generic', status: 'medium' },
    podgen: { text: 'High Quality (Grounded)', status: 'good' },
  },
  {
    id: 'cost',
    metric: 'Financial Cost',
    humanTeam: { text: '$18,000+ / mo', status: 'bad' },
    genericAi: { text: 'Low Software Cost', status: 'good' },
    podgen: { text: 'Fraction of Human Cost', status: 'good' },
  },
  {
    id: 'time',
    metric: 'Founder Time Spent',
    humanTeam: { text: 'Medium (Managing 5 people)', status: 'medium' },
    genericAi: { text: 'High Effort (Prompt Engineer)', status: 'bad' },
    podgen: { text: 'Zero Friction (2 texts/day)', status: 'good' },
  },
  {
    id: 'friction',
    metric: 'Operational Friction',
    humanTeam: { text: 'High (Slack ping-pong, delays)', status: 'medium' },
    genericAi: { text: 'High (Fragmented tools & copy-paste)', status: 'bad' },
    podgen: { text: 'Zero Friction (Autonomous Pipeline)', status: 'good' },
  },
];
