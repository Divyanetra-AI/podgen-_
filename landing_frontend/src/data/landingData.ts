// `from` drives which side of the thread each message renders on — the middle
// step is the only one you send, and showing that visually is what makes the
// exchange readable at a glance. The "You:" prefix that used to be baked into
// step 02's copy is now redundant and has been removed.
export const operationsWorkflow = [
  {
    step: '01',
    time: '08:00 AM',
    from: 'podgen' as const,
    title: 'Autonomous Morning Briefing',
    description: 'NetraSocial crawls your industry, identifies high-intent keyword opportunities, and sends 3 researched topic proposals to WhatsApp.',
    action: '⚡ 3 Topic Briefs Ready: 1. Serverless Ops, 2. AI Cost Reduction, 3. Multi-Cloud Strategy. Reply 1, 2, or 3.',
  },
  {
    step: '02',
    time: '08:05 AM',
    from: 'you' as const,
    title: 'Single Text Approval',
    description: 'Review the proposal on your phone during your morning routine. Reply with a single number or custom guidance.',
    action: 'Option 1 — but make it focused on B2B startups.',
  },
  {
    step: '03',
    time: '08:10 AM',
    from: 'podgen' as const,
    title: 'Multi-Channel Autonomous Fanout',
    description: 'NetraSocial generates the full SEO article, synthesizes the audio podcast, formats LinkedIn carousels & tweets, and dispatches across all channels.',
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
