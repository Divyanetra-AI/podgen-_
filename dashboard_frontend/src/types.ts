export interface BusinessProfile {
  clerk_user_id: string;
  contact_name: string;
  website_url: string;
  business_name: string;
  public_slug: string;
  blog_path_prefix: string;
  niche_summary: string;
  service_area: string;
  niche_json: Record<string, unknown>;
  audience_json: Record<string, unknown>;
  custom_topics: string[];
  onboarding_mode: string;
  whatsapp_phone: string;
  plan: '' | 'starter' | 'growth' | 'pro' | 'demo';
  approval_status: 'pending' | 'approved' | 'rejected';
  cadence: string;
  timezone: string;
  run_hour_local: number;
  publish_hour_local: number | null;
  anchor_weekday: number;
  onboarding_complete: boolean;
  last_run_at: string;
  next_run_at: string;
  // Set only when plan === 'demo', from the moment an admin grants it —
  // informational only (roughly when the 2 automatic runs will be done),
  // not what actually gates anything. Empty string for every non-demo plan.
  demo_expires_at: string;
  // The actual cap on a demo: starts at 2 on grant, decremented by the
  // scheduler on each automatic run, 0 once used up. There is no manual
  // trigger for demo at all. 0 for every non-demo plan.
  demo_runs_remaining: number;
  // Soft-delete kill switch, admin-set. Empty string = active. Everything
  // this client owns elsewhere is left untouched while this is set.
  deactivated_at: string;
  max_ad_budget_daily: number;
  created_at: string;
  updated_at: string;
}

export interface AdminClient extends BusinessProfile {
  email: string;
}

// A contact left on static/demo.html's "Not ready to sign up yet?" form —
// deliberately not tied to a Clerk user or business profile at all.
export interface DemoLead {
  id: string;
  contact: string;
  source: string;
  created_at: string;
}

export interface AdminClientDetail {
  profile: AdminClient;
  connections: {
    linkedin: boolean;
    linkedin_org: string;
    twitter: boolean;
    instagram: boolean;
    googlebusiness: boolean;
    facebook: boolean;
  };
  workflow_counts: Record<string, number>;
  workflow_total: number;
}

export interface AdminWorkflowSummary {
  id: string;
  status: WorkflowStatus;
  url: string;
  website_name: string;
  selected_topic: string;
  user_phone: string;
  created_at: string;
  updated_at: string;
  scheduled_publish_at: string;
  error_detail: string;
  // Append-only — every status this workflow has actually passed through.
  // Empty for rows that transitioned before this was added; only new
  // transitions are recorded.
  status_history: Array<{ status: WorkflowStatus | string; at: string }>;
}

export interface AdminScheduleFields {
  plan: 'starter' | 'growth' | 'pro' | 'demo';
  timezone: string;
  run_hour_local: number;
  publish_hour_local: number;
  anchor_weekday: number;
}

export interface Topic {
  title: string;
  description: string;
  category: string;
}

export interface BlogResult {
  meta_title: string;
  meta_description: string;
  slug: string;
  focus_keyword: string;
  secondary_keywords: string[];
  semantic_keywords: string[];
  estimated_read_time: string;
  blog_content: string;
  faq: Array<{ question: string; answer: string }>;
  internal_links: Array<{ anchor_text: string; suggested_url: string; placement_hint: string }>;
  tags: string[];
  seo_score_tips: string[];
  social_snippet: string;
}

export interface PodcastResult {
  episode_title: string;
  episode_description: string;
  duration_estimate: string;
  segments: Array<{ name: string; duration: string; tone: string; script: string }>;
  show_notes: string;
  social_media: { twitter: string; linkedin: string; instagram: string };
  seo_keywords: string[];
}

export interface AudioResult {
  audio: string;
  format: 'wav' | 'mp3';
  size_kb: number;
  engine: string;
  voice: string;
}

export interface CmsPost {
  id: string;
  title: string;
  slug: string;
  content?: string;
  excerpt: string;
  focus_keyword: string;
  tags: string[];
  status: 'draft' | 'approved' | 'published' | 'rejected';
  content_type: 'blog' | 'podcast';
  audio_url: string;
  cover_url?: string;
  clerk_user_id: string;
  website_name: string;
  word_count: number;
  seo_score: number;
  published_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  source: 'cms' | 'whatsapp_flow';
}

export interface AdminContentPost extends CmsPost {
  owner_email: string;
}

export interface GbpListing {
  description: string;
  issues: string[];
  categories: string;
  website: string;
  review_link: { review_url: string; message: string; whatsapp_share_url: string } | null;
}

export interface LinkedInStatus {
  connected: boolean;
  person_name?: string;
  person_email?: string;
  expires_at?: string | null;
}

export type ZernioStatus =
  | {
      connected: false;
      twitter_connected: boolean;
      instagram_connected: boolean;
      googlebusiness_connected: boolean;
      facebook_connected: boolean;
    }
  | {
      connected: true;
      posting_as: 'organization';
      organization_name: string;
      twitter_connected: boolean;
      instagram_connected: boolean;
      googlebusiness_connected: boolean;
      facebook_connected: boolean;
    }
  | {
      connected: true;
      posting_as: 'personal';
      organization_name: '';
      awaiting_org_selection: false;
      organizations: Array<Record<string, any>>;
      twitter_connected: boolean;
      instagram_connected: boolean;
      googlebusiness_connected: boolean;
      facebook_connected: boolean;
    };

export interface AdAccount {
  id: string;
  clerk_user_id: string;
  platform: 'metaads' | 'linkedinads';
  account_id: string;
  ad_account_id: string;
  ad_account_name: string;
  connected_at: string;
}

export interface AdCampaign {
  id: string;
  clerk_user_id: string;
  workflow_id: string;
  phone: string;
  platform: 'metaads' | 'linkedinads';
  zernio_ad_id: string;
  name: string;
  goal: 'awareness' | 'traffic' | 'engagement' | 'conversions';
  budget_amount: number;
  budget_type: string;
  schedule_start: string;
  schedule_end: string;
  creative: {
    headline: string;
    body: string;
    imageUrl: string;
    landingPageUrl: string;
    callToAction?: string;
  };
  targeting: { countries: string[]; age_min?: number; age_max?: number };
  status: 'proposed' | 'launching' | 'rejected' | 'live' | 'error' | 'completed';
  summary: string;
  metrics: Record<string, unknown>;
  proposed_at: string;
  approved_at: string;
  updated_at: string;
}

export interface GbpReview {
  id: string;
  clerk_user_id: string;
  phone: string;
  platform: 'googlebusiness' | 'facebook';
  account_id: string;
  zernio_review_id: string;
  rating: number;
  review_text: string;
  drafted_reply: string;
  status: 'pending_approval' | 'approved' | 'rejected' | 'posted' | 'error';
  error: string;
  review_created_at: string;
  created_at: string;
  replied_at: string;
}

export type WorkflowStatus =
  | 'submitted'
  | 'researching_topics'
  // Cold number: the UTILITY consent ping has been sent and we're waiting for
  // the recipient to reply, which opens the 24h window before topics go out.
  | 'session_pending'
  | 'waiting_selection'
  // Phase 3: page 2 of the topic list is being sent / the client asked to
  // change focus and we're waiting for it / new topics are being researched.
  | 'loading_more'
  | 'waiting_focus'
  // Write your own: waiting for the client's typed topic or news link.
  | 'waiting_custom'
  | 'researching_focus'
  | 'generating'
  | 'preview_sent'
  | 'waiting_approval'
  | 'approved'
  | 'rejected'
  | 'error';

export interface Workflow {
  id: string;
  user_phone: string;
  url: string;
  website_name: string;
  page_title: string;
  page_summary: string;
  topics: Topic[];
  selected_index: number;
  selected_topic: string;
  status: WorkflowStatus;
  linkedin_post: string;
  twitter_post: string;
  instagram_post: string;
  blog_cover_url: string;
  created_at: string;
  updated_at: string;
}
