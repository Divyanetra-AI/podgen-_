import React, { useEffect, useState } from 'react';
import { Twitter, Instagram, Facebook, Building2, User, CheckCircle2, MapPin } from 'lucide-react';
import { Card, CardHeader, Button, Badge, Select, ErrorBanner, PageHeader } from '../ui';
import {
  getLinkedInAuthUrl,
  getLinkedInStatus,
  disconnectLinkedIn,
  connectZernio,
  connectZernioPlatform,
  getZernioStatus,
  selectZernioOrg,
  disconnectZernio,
} from '../../api';
import type { LinkedInStatus, ZernioStatus } from '../../types';

function openOAuthPopup(url: string, messageType: string, onSuccess: () => void, onFail?: (msg: string) => void) {
  const w = 600,
    h = 700;
  const left = Math.max(0, (screen.width - w) / 2);
  const top = Math.max(0, (screen.height - h) / 2);
  const popup = window.open(url, 'oauth_popup', `width=${w},height=${h},left=${left},top=${top},toolbar=no,menubar=no,scrollbars=yes`);
  if (!popup || popup.closed) {
    onFail?.('Popup was blocked. Please allow popups for this site, then try again.');
    return;
  }
  let done = false;
  const onMsg = (ev: MessageEvent) => {
    if (!ev.data || (ev.data.type !== messageType && ev.data.type !== 'ZERNIO_LINKEDIN_CONNECTED')) return;
    done = true;
    window.removeEventListener('message', onMsg);
    if (ev.data.success === false) {
      onFail?.(ev.data.message || 'Connection failed.');
    } else {
      onSuccess();
    }
  };
  window.addEventListener('message', onMsg);
  const poll = setInterval(() => {
    if (popup.closed) {
      clearInterval(poll);
      window.removeEventListener('message', onMsg);
      if (done) onSuccess();
    }
  }, 600);
}

const PlatformRow: React.FC<{
  icon: React.ReactNode;
  title: string;
  sub: string;
  connected: boolean;
  connectedLabel?: string;
  onConnect: () => void;
  onDisconnect: () => void;
  busy?: boolean;
}> = ({ icon, title, sub, connected, connectedLabel, onConnect, onDisconnect, busy }) => (
  <div className="flex items-center justify-between gap-4 p-5 border border-slate-200 rounded-2xl">
    <div className="flex items-center gap-3.5 min-w-0">
      <div className="w-11 h-11 rounded-xl bg-slate-50 border border-slate-200 flex items-center justify-center shrink-0">
        {icon}
      </div>
      <div className="min-w-0">
        <div className="font-bold text-slate-900">{title}</div>
        <div className="text-sm text-slate-500 truncate">
          {connected ? connectedLabel || 'Connected' : sub}
        </div>
      </div>
    </div>
    {connected ? (
      <div className="flex items-center gap-2 shrink-0">
        <Badge color="emerald">
          <CheckCircle2 className="w-3 h-3" /> Connected
        </Badge>
        <Button variant="secondary" onClick={onDisconnect} loading={busy}>
          Disconnect
        </Button>
      </div>
    ) : (
      <Button onClick={onConnect} loading={busy}>
        Connect
      </Button>
    )}
  </div>
);

export const ConnectSocials: React.FC = () => {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<string | null>(null);

  const [li, setLi] = useState<LinkedInStatus | null>(null);
  const [zernio, setZernio] = useState<ZernioStatus | null>(null);
  const [selectedOrg, setSelectedOrg] = useState('');

  const loadAll = () => {
    getLinkedInStatus()
      .then(setLi)
      .catch(() => setLi({ connected: false }));
    getZernioStatus()
      .then(setZernio)
      .catch(() =>
        setZernio({
          connected: false,
          twitter_connected: false,
          instagram_connected: false,
          googlebusiness_connected: false,
          facebook_connected: false,
        })
      );
  };

  useEffect(loadAll, []);

  const withBusy = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    setError('');
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.');
    } finally {
      setBusy(null);
    }
  };

  const connectPersonalLinkedIn = () =>
    withBusy('li', async () => {
      const { auth_url } = await getLinkedInAuthUrl();
      openOAuthPopup(auth_url, 'LINKEDIN_AUTH', loadAll, setError);
    });

  const connectCompanyLinkedIn = () =>
    withBusy('zernio-li', async () => {
      const { url } = await connectZernio();
      openOAuthPopup(url, 'ZERNIO_LINKEDIN_CONNECTED', loadAll, setError);
    });

  const connectPlatform = (platform: 'twitter' | 'instagram' | 'googlebusiness' | 'facebook') =>
    withBusy(`zernio-${platform}`, async () => {
      const { url } = await connectZernioPlatform(platform);
      openOAuthPopup(url, 'ZERNIO_LINKEDIN_CONNECTED', loadAll, setError);
    });

  const orgs = zernio && zernio.connected && zernio.posting_as === 'personal' ? zernio.organizations : [];
  const needsOrgPick = zernio && zernio.connected && zernio.posting_as === 'personal';

  return (
    <div>
      <PageHeader title="Connect Socials" sub="Every platform NetraSocial can publish to on your behalf." />
      {error && <div className="mb-4">
        <ErrorBanner message={error} />
      </div>}

      <Card className="mb-5">
        <CardHeader title="LinkedIn" sub="Two separate connections — pick either or both." />
        <div className="p-6 space-y-4">
          <PlatformRow
            icon={<User className="w-5 h-5 text-slate-500" />}
            title="Personal profile"
            sub="Post directly to your own LinkedIn profile."
            connected={!!li?.connected}
            connectedLabel={li?.connected ? `Connected as ${li.person_name}` : undefined}
            onConnect={connectPersonalLinkedIn}
            onDisconnect={() => withBusy('li', async () => { await disconnectLinkedIn(); loadAll(); })}
            busy={busy === 'li'}
          />
          <PlatformRow
            icon={<Building2 className="w-5 h-5 text-slate-500" />}
            title="Company page"
            sub="Post as your organization."
            connected={!!zernio?.connected}
            connectedLabel={
              zernio?.connected && zernio.posting_as === 'organization'
                ? `Connected — ${zernio.organization_name}`
                : zernio?.connected
                ? 'Connected — choose a company page below'
                : undefined
            }
            onConnect={connectCompanyLinkedIn}
            onDisconnect={() => withBusy('zernio-li', async () => { await disconnectZernio(); loadAll(); })}
            busy={busy === 'zernio-li'}
          />
          {needsOrgPick && orgs.length > 0 && (
            <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 flex items-center gap-3">
              <Select value={selectedOrg} onChange={(e) => setSelectedOrg(e.target.value)} className="flex-1">
                <option value="">Choose a company page…</option>
                {orgs.map((o: any, i: number) => (
                  <option key={i} value={o.organizationalTarget || o.urn || i}>
                    {o.localizedName || o.name || `Page ${i + 1}`}
                  </option>
                ))}
              </Select>
              <Button
                disabled={!selectedOrg}
                loading={busy === 'select-org'}
                onClick={() =>
                  withBusy('select-org', async () => {
                    await selectZernioOrg(selectedOrg);
                    loadAll();
                  })
                }
              >
                Confirm
              </Button>
            </div>
          )}
        </div>
      </Card>

      <Card>
        <CardHeader title="Other platforms" />
        <div className="p-6 space-y-4">
          <PlatformRow
            icon={<Twitter className="w-5 h-5 text-slate-500" />}
            title="Twitter / X"
            sub="Publish threads automatically after WhatsApp approval."
            connected={!!zernio?.twitter_connected}
            onConnect={() => connectPlatform('twitter')}
            onDisconnect={() => withBusy('zernio-li', async () => { await disconnectZernio(); loadAll(); })}
            busy={busy === 'zernio-twitter'}
          />
          <PlatformRow
            icon={<Instagram className="w-5 h-5 text-slate-500" />}
            title="Instagram"
            sub="Publish a cover image + caption after approval."
            connected={!!zernio?.instagram_connected}
            onConnect={() => connectPlatform('instagram')}
            onDisconnect={() => withBusy('zernio-li', async () => { await disconnectZernio(); loadAll(); })}
            busy={busy === 'zernio-instagram'}
          />
          <PlatformRow
            icon={<MapPin className="w-5 h-5 text-slate-500" />}
            title="Google Business Profile"
            sub="Show up fresh on Google Search & Maps — a locally-grounded post every run, so your listing never goes stale."
            connected={!!zernio?.googlebusiness_connected}
            onConnect={() => connectPlatform('googlebusiness')}
            onDisconnect={() => withBusy('zernio-li', async () => { await disconnectZernio(); loadAll(); })}
            busy={busy === 'zernio-googlebusiness'}
          />
          <PlatformRow
            icon={<Facebook className="w-5 h-5 text-slate-500" />}
            title="Facebook"
            sub="Publish a dedicated feed graphic + caption to your Page after approval."
            connected={!!zernio?.facebook_connected}
            onConnect={() => connectPlatform('facebook')}
            onDisconnect={() => withBusy('zernio-li', async () => { await disconnectZernio(); loadAll(); })}
            busy={busy === 'zernio-facebook'}
          />
        </div>
      </Card>
    </div>
  );
};
