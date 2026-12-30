import type {
  AdAccount,
  AdCampaign,
  AdminClient,
  AdminClientDetail,
  AdminContentPost,
  AdminScheduleFields,
  AdminWorkflowSummary,
  AudioResult,
  BlogResult,
  BusinessProfile,
  CmsPost,
  DemoLead,
  GbpListing,
  GbpReview,
  LinkedInStatus,
  PodcastResult,
  Topic,
  Workflow,
  ZernioStatus,
} from './types';

// static/index.html defines these globally (non-module <script>): getToken()
// fetches the current Clerk session token, S holds shared frontend state
// (site name, business profile, admin flag). Both are real `window`
// properties by the time this bundle runs — getToken() is a plain top-level
// function in a classic script (auto-attaches to window); S is bridged
// explicitly via `window.S = S` alongside the dash-root mount.
declare global {
  interface Window {
    getToken?: () => Promise<string>;
    S?: {
      site?: string | null;
      user?: string | null;
      isAdmin?: boolean;
      businessProfile?: BusinessProfile | null;
    };
    doLogout?: () => Promise<void>;
    /** Show the public homepage without signing out. */
    goSite?: () => void;
  }
}

class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const token = (await window.getToken?.()) || '';
  const res = await fetch(path, {
    method,
    headers: {
      'Content-Type': 'application/json',
      Authorization: token ? `Bearer ${token}` : '',
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new ApiError(data.detail || `HTTP ${res.status}`, res.status);
  }
  return data as T;
}

const get = <T>(path: string) => request<T>('GET', path);
const post = <T>(path: string, body?: unknown) => request<T>('POST', path, body ?? {});
const patch = <T>(path: string, body?: unknown) => request<T>('PATCH', path, body ?? {});
const del = <T>(path: string) => request<T>('DELETE', path);

export { ApiError };

// ── Business profile / settings ──────────────────────────────────────────
export const getBusinessProfile = () => get<BusinessProfile>('/api/business/me');
export const patchBusinessProfile = (fields: Partial<BusinessProfile>) =>
  patch<{ success: true; profile: BusinessProfile }>('/api/business/profile', fields);
export const setPlan = (plan: 'starter' | 'growth' | 'pro') =>
  post<{ success: true; plan: BusinessProfile['plan']; cadence: string }>('/api/business/plan', { plan });
export const setWebsite = (fields: { business_name: string; website_url: string; blog_path_prefix: string }) =>
  post<{ success: true; profile: BusinessProfile }>('/api/business/website', fields);

// ── Blog / Podcast generation ─────────────────────────────────────────────
export const suggestTopics = (website_name: string, api_key?: string) =>
  post<{ topics: Topic[] }>('/api/suggest/topics', { website_name, api_key });

export const generateBlog = (params: {
  website_name: string;
  topic: string;
  keywords?: string;
  tone?: string;
  word_count?: number;
  api_key?: string;
}) => post<BlogResult>('/api/generate/blog', params);

export const generatePodcast = (params: {
  website_name: string;
  topic: string;
  duration_minutes?: number;
  blog_content?: string;
  api_key?: string;
}) => post<PodcastResult>('/api/generate/podcast', params);

export const generateAudio = (script_text: string, voice?: string) =>
  post<AudioResult>('/api/generate/audio', { script_text, voice });

export const notifyWhatsapp = (params: {
  to_number: string;
  blog_title: string;
  blog_desc: string;
  blog_slug: string;
  read_time?: string;
  tags?: string[];
}) => post<{ success: true; approval_id: string }>('/api/notify/whatsapp', params);

export const generateSocialSnippet = (
  platform: 'linkedin' | 'twitter' | 'instagram',
  article_content: string,
  topic: string,
  website_name?: string
) =>
  post<{ success: true; platform: string; post_text: string }>('/api/generate-social', {
    platform,
    topic,
    article_content,
    website_name,
  });

// ── Content Library (Internal CMS) ────────────────────────────────────────
export const listCmsPosts = () => get<{ posts: CmsPost[] }>('/api/internal/cms/posts').then((d) => d.posts);
export const saveCmsPost = (params: {
  title: string;
  slug?: string;
  content?: string;
  excerpt?: string;
  focus_keyword?: string;
  tags?: string[];
  website_name?: string;
  word_count?: number;
  seo_score?: number;
  content_type?: CmsPost['content_type'];
}) => post<{ success: true; post_id: string; status: 'draft' }>('/api/internal/cms/posts', params);
export const getCmsPost = (id: string) => get<CmsPost>(`/api/internal/cms/posts/${id}`);
export const updateCmsPost = (id: string, fields: { title?: string; content?: string; excerpt?: string }) =>
  patch<CmsPost>(`/api/internal/cms/posts/${id}`, fields);
export const uploadPodcastAudio = async (id: string, audio: Blob): Promise<CmsPost> => {
  const token = (await window.getToken?.()) || '';
  const res = await fetch(`/api/internal/cms/posts/${id}/audio`, {
    method: 'POST',
    headers: { 'Content-Type': audio.type, Authorization: token ? `Bearer ${token}` : '' },
    body: audio,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(data.detail || `HTTP ${res.status}`, res.status);
  return data as CmsPost;
};
export const updateCmsPostStatus = (id: string, status: CmsPost['status']) =>
  patch<{ success: true }>(`/api/internal/cms/posts/${id}/status`, { status });
export const deleteCmsPost = (id: string) => del<{ success: true }>(`/api/internal/cms/posts/${id}`);

// ── LinkedIn (direct OAuth, personal profile) ─────────────────────────────
export const getLinkedInAuthUrl = () => get<{ auth_url: string }>('/api/linkedin/auth-url');
export const getLinkedInStatus = () => get<LinkedInStatus>('/api/linkedin/status');
export const disconnectLinkedIn = () => post<{ success: true }>('/api/linkedin/disconnect');

// ── Zernio (company page LinkedIn + Twitter/X + Instagram) ────────────────
export const connectZernio = () => post<{ url: string }>('/api/zernio/connect');
export const connectZernioPlatform = (platform: 'twitter' | 'instagram' | 'googlebusiness' | 'facebook') =>
  post<{ url: string }>('/api/zernio/connect-platform', { platform });
/** check=false answers from our own records only, without asking each platform. */
export const getZernioStatus = (check = true) => get<ZernioStatus>(`/api/zernio/status?check=${check}`);
export const selectZernioOrg = (organization_urn: string, organization_name?: string) =>
  post<{ success: true }>('/api/zernio/select-org', { organization_urn, organization_name });
export const disconnectZernio = (platform: 'linkedin' | 'twitter' | 'instagram' | 'googlebusiness' | 'facebook') =>
  post<{ success: true }>('/api/zernio/disconnect', { platform });

// ── Ads ────────────────────────────────────────────────────────────────────
export const connectAds = (platform: 'metaads' | 'linkedinads') =>
  post<{ url: string }>('/api/ads/connect', { platform });
export const disconnectAds = (platform: 'metaads' | 'linkedinads') =>
  post<{ success: true }>('/api/ads/disconnect', { platform });
export const getAdAccounts = () => get<{ accounts: AdAccount[] }>('/api/ads/accounts').then((d) => d.accounts);
export const setAdBudget = (max_daily_budget: number) =>
  post<{ success: true; max_daily_budget: number }>('/api/ads/budget', { max_daily_budget });
export const getAdCampaigns = () => 
  get<{ campaigns: AdCampaign[] }>('/api/ads/campaigns').then((d) => d.campaigns);
export const approveAdCampaign = (id: string) =>
  post<{ success: true; campaign: AdCampaign }>(`/api/ads/campaigns/${id}/approve`);
export const rejectAdCampaign = (id: string) =>
  post<{ success: true; campaign: AdCampaign }>(`/api/ads/campaigns/${id}/reject`);

// ── GBP review auto-responder ───────────────────────────────────────────────
export const getGbpOverview = () => get<{ connected: boolean; reviews: GbpReview[] }>('/api/gbp/overview');
export const approveGbpReview = (id: string) =>
  post<{ success: true; review: GbpReview }>(`/api/gbp/reviews/${id}/approve`);
export const rejectGbpReview = (id: string) =>
  post<{ success: true; review: GbpReview }>(`/api/gbp/reviews/${id}/reject`);
export const regenerateGbpReview = (id: string) =>
  post<{ success: true; review: GbpReview }>(`/api/gbp/reviews/${id}/regenerate`);

// ── GBP listing optimization + review-request link ──────────────────────────
export const getGbpListing = () => get<GbpListing>('/api/gbp/listing');
export const draftGbpDescription = () =>
  post<{ success: true; description: string }>('/api/gbp/listing/description/draft');
export const applyGbpDescription = (description: string) =>
  post<{ success: true }>('/api/gbp/listing/description/apply', { description });

// ── WhatsApp pipeline ───────────────────────────────────────────────────────
export const startWorkflow = (params: { url: string; user_phone?: string; website_name?: string; is_demo?: boolean }) =>
  post<{ success: true; workflow_id: string; status: string; page_title: string }>(
    '/api/workflow/start',
    params
  );
export const getWorkflow = (id: string) => get<Workflow>(`/api/workflow/${id}`);
export const cancelWorkflow = (id: string) =>
  post<{ success: true; status: string }>(`/api/workflow/${id}/cancel`);
export const abandonWorkflow = (user_phone?: string) =>
  post<{ success: true; cancelled: boolean; workflow_id?: string }>('/api/workflow/abandon', {
    user_phone,
  });

// ── Admin ────────────────────────────────────────────────────────────────
export const getAdminLeads = () => get<{ leads: DemoLead[] }>('/api/admin/leads').then((d) => d.leads);
export const getAdminClients = () => get<{ clients: AdminClient[] }>('/api/admin/clients').then((d) => d.clients);
export const getAdminContent = () => get<{ posts: AdminContentPost[] }>('/api/admin/content').then((d) => d.posts);
export const getAdminContentPost = (id: string) => get<CmsPost>(`/api/admin/content/${id}`);
export const reviewClient = (
  clerk_user_id: string,
  approval_status: 'approved' | 'rejected',
  plan?: string
) =>
  post<{ success: true; plan: string | null }>(`/api/admin/clients/${clerk_user_id}/review`, {
    approval_status,
    plan,
  });
export const getAdminClientDetail = (clerk_user_id: string) =>
  get<AdminClientDetail>(`/api/admin/clients/${clerk_user_id}`);
export const getAdminClientWorkflows = (clerk_user_id: string) =>
  get<{ workflows: AdminWorkflowSummary[] }>(`/api/admin/clients/${clerk_user_id}/workflows`).then((d) => d.workflows);
export const triggerAdminRun = (clerk_user_id: string) =>
  post<{ success: true }>(`/api/admin/clients/${clerk_user_id}/trigger-run`);
export const updateAdminSchedule = (clerk_user_id: string, fields: Partial<AdminScheduleFields>) =>
  post<{ success: true; profile: BusinessProfile }>(`/api/admin/clients/${clerk_user_id}/schedule`, fields);
export const deactivateClient = (clerk_user_id: string) =>
  post<{ success: true; profile: BusinessProfile }>(`/api/admin/clients/${clerk_user_id}/deactivate`);
export const reactivateClient = (clerk_user_id: string) =>
  post<{ success: true; profile: BusinessProfile }>(`/api/admin/clients/${clerk_user_id}/reactivate`);
