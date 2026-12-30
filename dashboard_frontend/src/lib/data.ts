import {
  getAdAccounts,
  getAdCampaigns,
  getAdminClients,
  getAdminContent,
  getAdminLeads,
  getGbpOverview,
  getLinkedInStatus,
  getZernioStatus,
  listCmsPosts,
} from '../api';
import type { LinkedInStatus, ZernioStatus } from '../types';
import { mutate, peek, prefetch, refresh, useResource } from './resource';

// Every resource the dashboard shares between sections, in one place, so the
// Home page and the section it summarises can never disagree.

export const KEYS = {
  library: 'library',
  linkedin: 'linkedin',
  zernio: 'zernio',
  adAccounts: 'ad-accounts',
  adCampaigns: 'ad-campaigns',
  gbp: 'gbp',
  gbpListing: 'gbp-listing',
  adminClients: 'admin-clients',
  adminContent: 'admin-content',
  adminLeads: 'admin-leads',
} as const;

export const useLibrary = () => useResource(KEYS.library, listCmsPosts);
export const useLinkedIn = () => useResource(KEYS.linkedin, getLinkedInStatus);
export const useZernio = () => useResource(KEYS.zernio, loadZernio);
export const useAdAccounts = () => useResource(KEYS.adAccounts, getAdAccounts);
export const useAdCampaigns = () => useResource(KEYS.adCampaigns, getAdCampaigns);
export const useGbp = () => useResource(KEYS.gbp, getGbpOverview);
export const useAdminClients = () => useResource(KEYS.adminClients, getAdminClients);
export const useAdminContent = () => useResource(KEYS.adminContent, getAdminContent);
export const useAdminLeads = () => useResource(KEYS.adminLeads, getAdminLeads);

/**
 * The full check also asks each platform about new connections, which takes a
 * moment. With nothing on screen yet, answer from our own records first and
 * let the full check follow.
 */
async function loadZernio(): Promise<ZernioStatus> {
  if (peek(KEYS.zernio)) return getZernioStatus();
  const quick = await getZernioStatus(false);
  setTimeout(() => void refresh(KEYS.zernio, () => getZernioStatus()), 0);
  return quick;
}

export const refreshLibrary = () => refresh(KEYS.library, listCmsPosts);

/** After connecting or disconnecting anything. */
export async function refreshConnections() {
  // Zernio first: its check records a new connection, which the others read.
  await Promise.all([refresh(KEYS.zernio, () => getZernioStatus()), refresh(KEYS.linkedin, getLinkedInStatus)]);
  await Promise.all([refresh(KEYS.gbp, getGbpOverview), refresh(KEYS.adAccounts, getAdAccounts)]);
}

/** Warm every section as soon as the user is signed in. */
export function prefetchAll(isAdmin: boolean) {
  prefetch(KEYS.library, listCmsPosts);
  prefetch(KEYS.zernio, loadZernio);
  prefetch(KEYS.linkedin, getLinkedInStatus);
  prefetch(KEYS.gbp, getGbpOverview);
  prefetch(KEYS.adCampaigns, getAdCampaigns);
  prefetch(KEYS.adAccounts, getAdAccounts);
  if (isAdmin) {
    prefetch(KEYS.adminClients, getAdminClients);
    prefetch(KEYS.adminContent, getAdminContent);
    prefetch(KEYS.adminLeads, getAdminLeads);
  }
}

export type SocialPlatform = 'linkedin' | 'twitter' | 'instagram' | 'googlebusiness' | 'facebook';

/** Mark one platform as off, leaving every other connection untouched. */
export function markDisconnected(platform: SocialPlatform | 'linkedin-personal') {
  if (platform === 'linkedin-personal') {
    mutate<LinkedInStatus>(KEYS.linkedin, () => ({ connected: false }));
    return;
  }
  mutate<ZernioStatus>(KEYS.zernio, (z) => {
    if (platform !== 'linkedin') return { ...z, [`${platform}_connected`]: false };
    return {
      connected: false,
      twitter_connected: z.twitter_connected,
      instagram_connected: z.instagram_connected,
      googlebusiness_connected: z.googlebusiness_connected,
      facebook_connected: z.facebook_connected,
    };
  });
}
