import type { BusinessProfile } from '../types';

const DEFAULTS: BusinessProfile = {
  clerk_user_id: '',
  contact_name: '',
  website_url: '',
  business_name: '',
  public_slug: '',
  blog_path_prefix: '/blog',
  niche_summary: '',
  service_area: '',
  niche_json: {},
  audience_json: {},
  custom_topics: [],
  onboarding_mode: '',
  whatsapp_phone: '',
  plan: '',
  approval_status: 'pending',
  cadence: '',
  timezone: 'Asia/Kolkata',
  run_hour_local: 8,
  publish_hour_local: null,
  anchor_weekday: 0,
  onboarding_complete: false,
  last_run_at: '',
  next_run_at: '',
  demo_expires_at: '',
  demo_runs_remaining: 0,
  deactivated_at: '',
  max_ad_budget_daily: 0,
  created_at: '',
  updated_at: '',
};

/** Admins can have no saved profile, in which case the API sends a stub. */
export const completeProfile = (p: Partial<BusinessProfile>): BusinessProfile => ({ ...DEFAULTS, ...p });

export type PaidPlan = 'starter' | 'growth' | 'pro';

export const PLANS: Array<{ id: PaidPlan; label: string; rhythm: string; cadence: string }> = [
  { id: 'starter', label: 'Starter', rhythm: 'New content every week', cadence: 'weekly' },
  { id: 'growth', label: 'Growth', rhythm: 'New content every 3 days', cadence: '3_days' },
  { id: 'pro', label: 'Pro', rhythm: 'New content every weekday', cadence: 'weekdays' },
];

export const planLabel = (plan: string) => (plan === 'demo' ? 'Demo' : PLANS.find((p) => p.id === plan)?.label ?? '');

/** When the automatic pipeline will next run, or null if it won't. */
export function nextRun(p: BusinessProfile): Date | null {
  const active =
    p.onboarding_complete &&
    p.approval_status === 'approved' &&
    !p.deactivated_at &&
    p.whatsapp_phone.length >= 8 &&
    (p.plan !== 'demo' || p.demo_runs_remaining > 0);
  return active && p.next_run_at ? new Date(p.next_run_at) : null;
}
