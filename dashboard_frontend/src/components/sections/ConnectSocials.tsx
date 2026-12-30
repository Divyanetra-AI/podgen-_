import React, { useState } from 'react';
import { CheckCircle2 } from 'lucide-react';
import { BrandTile, type Brand } from '../BrandIcon';
import { Badge, Button, Card, CardHeader, ConfirmButton, ErrorBanner, LoadError, PageHeader, Select, toast } from '../ui';
import {
  connectZernio,
  connectZernioPlatform,
  disconnectLinkedIn,
  disconnectZernio,
  getLinkedInAuthUrl,
  selectZernioOrg,
} from '../../api';
import { markDisconnected, refreshConnections, useLinkedIn, useZernio, type SocialPlatform } from '../../lib/data';
import { openOAuthPopup } from '../../lib/oauth';

type RowId = SocialPlatform | 'linkedin-personal';

const Row: React.FC<{
  brand: Brand;
  title: string;
  sub: string;
  /** undefined while we don't know yet. */
  connected: boolean | undefined;
  detail?: string;
  busy: boolean;
  onConnect: () => void;
  onDisconnect: () => void;
}> = ({ brand, title, sub, connected, detail, busy, onConnect, onDisconnect }) => (
  <div className="flex flex-wrap items-center gap-x-4 gap-y-3 px-5 sm:px-6 py-4">
    <BrandTile brand={brand} />
    <div className="min-w-0 flex-1 basis-48">
      <div className="font-bold text-slate-900">{title}</div>
      <div className="text-sm text-slate-500">{connected ? detail || 'Ready to publish.' : sub}</div>
    </div>
    {connected === undefined ? (
      <div className="h-10 w-24 rounded-xl bg-slate-100 animate-pulse" />
    ) : connected ? (
      <div className="flex items-center gap-3">
        <Badge color="emerald">
          <CheckCircle2 className="w-3 h-3" /> Connected
        </Badge>
        <ConfirmButton confirmLabel={`Disconnect ${title}?`} onConfirm={onDisconnect} loading={busy}>
          Disconnect
        </ConfirmButton>
      </div>
    ) : (
      <Button onClick={onConnect} loading={busy}>
        Connect
      </Button>
    )}
  </div>
);

const OTHERS: Array<{ id: Exclude<SocialPlatform, 'linkedin'>; brand: Brand; title: string; sub: string }> = [
  { id: 'instagram', brand: 'instagram', title: 'Instagram', sub: 'Publish an image and caption after you approve.' },
  { id: 'facebook', brand: 'facebook', title: 'Facebook', sub: 'Publish a graphic and caption to your Page.' },
  { id: 'twitter', brand: 'x', title: 'X', sub: 'Publish a post after you approve.' },
  {
    id: 'googlebusiness',
    brand: 'googlebusiness',
    title: 'Google Business Profile',
    sub: 'Keep your listing on Search and Maps fresh with local posts.',
  },
];

export const ConnectSocials: React.FC = () => {
  const linkedin = useLinkedIn();
  const zernio = useZernio();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<RowId | 'org' | null>(null);
  const [org, setOrg] = useState('');

  const z = zernio.data;
  const li = linkedin.data;

  const run = async (id: RowId | 'org', work: () => Promise<void>) => {
    setBusy(id);
    setError('');
    try {
      await work();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong. Please try again.');
    } finally {
      setBusy(null);
    }
  };

  const connect = (id: RowId) =>
    run(id, async () => {
      const url =
        id === 'linkedin-personal'
          ? (await getLinkedInAuthUrl()).auth_url
          : id === 'linkedin'
          ? (await connectZernio()).url
          : (await connectZernioPlatform(id)).url;
      openOAuthPopup(url, () => void refreshConnections(), setError);
    });

  const disconnect = (id: RowId, name: string) =>
    run(id, async () => {
      await (id === 'linkedin-personal' ? disconnectLinkedIn() : disconnectZernio(id));
      markDisconnected(id);
      void refreshConnections();
      toast(`${name} disconnected`);
    });

  const pages = z?.connected && z.posting_as === 'personal' ? z.organizations : [];
  // A failed check must not look like "nothing is connected".
  const failed = (!z && zernio.error) || (!li && linkedin.error);

  return (
    <div>
      <PageHeader title="Connect Socials" sub="Choose where NetraSocial can publish for you. Each account is separate, so you can turn one off without affecting the rest." />
      {error && (
        <div className="mb-4">
          <ErrorBanner message={error} />
        </div>
      )}
      {failed ? (
        <LoadError message={failed} onRetry={() => void refreshConnections()} />
      ) : (
        <>
          <Card className="mb-6">
            <CardHeader title="LinkedIn" sub="Connect your own profile, your company page, or both." />
            <div className="divide-y divide-slate-100">
              <Row
                brand="linkedin"
                title="LinkedIn profile"
                sub="Post to your personal profile."
                connected={li?.connected}
                detail={li?.person_name ? `Connected as ${li.person_name}` : undefined}
                busy={busy === 'linkedin-personal'}
                onConnect={() => connect('linkedin-personal')}
                onDisconnect={() => disconnect('linkedin-personal', 'LinkedIn profile')}
              />
              <Row
                brand="linkedin"
                title="LinkedIn company page"
                sub="Post as your business."
                connected={z?.connected}
                detail={
                  z?.connected && z.posting_as === 'organization'
                    ? `Posting as ${z.organization_name || 'your company page'}`
                    : pages.length > 0
                    ? 'Choose which page to post as below.'
                    : 'Posting as the connected LinkedIn account.'
                }
                busy={busy === 'linkedin'}
                onConnect={() => connect('linkedin')}
                onDisconnect={() => disconnect('linkedin', 'LinkedIn company page')}
              />
              {pages.length > 0 && (
                <div className="flex flex-wrap items-center gap-3 bg-emerald-50 px-5 sm:px-6 py-4">
                  <Select value={org} onChange={(e) => setOrg(e.target.value)} className="flex-1 basis-56 !bg-white" aria-label="Company page">
                    <option value="">Choose a company page</option>
                    {pages.map((o) => (
                      <option key={o.urn} value={o.urn}>
                        {o.name || o.urn}
                      </option>
                    ))}
                  </Select>
                  <Button
                    disabled={!org}
                    loading={busy === 'org'}
                    onClick={() =>
                      run('org', async () => {
                        await selectZernioOrg(org, pages.find((o) => o.urn === org)?.name);
                        await refreshConnections();
                        toast('Company page saved');
                      })
                    }
                  >
                    Use this page
                  </Button>
                </div>
              )}
            </div>
          </Card>

          <Card>
            <CardHeader title="Other platforms" />
            <div className="divide-y divide-slate-100">
              {OTHERS.map((p) => (
                <Row
                  key={p.id}
                  brand={p.brand}
                  title={p.title}
                  sub={p.sub}
                  connected={z?.[`${p.id}_connected`]}
                  busy={busy === p.id}
                  onConnect={() => connect(p.id)}
                  onDisconnect={() => disconnect(p.id, p.title)}
                />
              ))}
            </div>
          </Card>
        </>
      )}
    </div>
  );
};
