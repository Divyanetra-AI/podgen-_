import React, { useEffect, useState } from 'react';
import { ArrowRight, CalendarClock, CheckCircle2, FileText, Link2, PenLine, ShieldAlert } from 'lucide-react';
import { Card, PageHeader, Badge } from '../ui';
import { listCmsPosts, getAdCampaigns, getZernioStatus, getLinkedInStatus } from '../../api';
import type { BusinessProfile } from '../../types';

const PLAN_LABELS: Record<string, string> = {
  starter: 'Starter (weekly)',
  growth: 'Growth (daily)',
  pro: 'Pro (daily)',
};

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

function formatHour(hour: number) {
  const h = ((hour % 24) + 24) % 24;
  const period = h < 12 ? 'AM' : 'PM';
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return `${h12}:00 ${period}`;
}

export const Overview: React.FC<{ profile: BusinessProfile; onNavigate: (id: string) => void }> = ({
  profile,
  onNavigate,
}) => {
  const [stats, setStats] = useState<{
    posts: number;
    pendingCampaigns: number;
    connectedAccounts: number;
  } | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.allSettled([listCmsPosts('all'), getAdCampaigns(), getZernioStatus(), getLinkedInStatus()]).then(
      ([cms, ads, zernio, linkedin]) => {
        if (cancelled) return;
        const posts = cms.status === 'fulfilled' ? cms.value.counts.total : 0;
        const pendingCampaigns =
          ads.status === 'fulfilled' ? ads.value.campaigns.filter((c) => c.status === 'proposed').length : 0;
        let connectedAccounts = 0;
        if (zernio.status === 'fulfilled' && zernio.value.connected) connectedAccounts++;
        if (zernio.status === 'fulfilled' && zernio.value.twitter_connected) connectedAccounts++;
        if (zernio.status === 'fulfilled' && zernio.value.instagram_connected) connectedAccounts++;
        if (zernio.status === 'fulfilled' && zernio.value.googlebusiness_connected) connectedAccounts++;
        if (zernio.status === 'fulfilled' && zernio.value.facebook_connected) connectedAccounts++;
        if (linkedin.status === 'fulfilled' && linkedin.value.connected) connectedAccounts++;
        setStats({ posts, pendingCampaigns, connectedAccounts });
      }
    );
    return () => {
      cancelled = true;
    };
  }, []);

  const approvalBadge =
    profile.approval_status === 'approved' ? (
      <Badge color="emerald">Approved</Badge>
    ) : profile.approval_status === 'rejected' ? (
      <Badge color="rose">Rejected</Badge>
    ) : (
      <Badge color="amber">Pending review</Badge>
    );

  return (
    <div>
      <PageHeader title="Overview" sub={`Welcome back${profile.business_name ? `, ${profile.business_name}` : ''}.`} />

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-6">
        <Card className="p-5">
          <div className="flex items-center gap-2 text-slate-400 text-xs font-bold uppercase tracking-wide mb-2">
            <FileText className="w-3.5 h-3.5" /> Content in library
          </div>
          <div className="text-3xl font-black text-slate-900">{stats ? stats.posts : '—'}</div>
        </Card>
        <Card className="p-5">
          <div className="flex items-center gap-2 text-slate-400 text-xs font-bold uppercase tracking-wide mb-2">
            <ShieldAlert className="w-3.5 h-3.5" /> Campaigns awaiting approval
          </div>
          <div className="text-3xl font-black text-slate-900">{stats ? stats.pendingCampaigns : '—'}</div>
        </Card>
        <Card className="p-5">
          <div className="flex items-center gap-2 text-slate-400 text-xs font-bold uppercase tracking-wide mb-2">
            <Link2 className="w-3.5 h-3.5" /> Connected accounts
          </div>
          <div className="text-3xl font-black text-slate-900">{stats ? stats.connectedAccounts : '—'}</div>
        </Card>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-6">
        <Card className="p-6">
          <div className="flex items-center gap-2 text-slate-900 font-bold text-sm mb-3">
            <CheckCircle2 className="w-4 h-4 text-emerald-600" /> Plan status
          </div>
          <div className="flex items-center gap-2 mb-1">
            <span className="text-lg font-bold text-slate-900">
              {PLAN_LABELS[profile.plan] || 'No plan selected'}
            </span>
            {approvalBadge}
          </div>
          <p className="text-sm text-slate-500">
            {profile.approval_status === 'approved'
              ? 'Your account is active and the automated pipeline is running.'
              : 'An admin needs to approve your plan before the pipeline starts.'}
          </p>
        </Card>

        <Card className="p-6">
          <div className="flex items-center gap-2 text-slate-900 font-bold text-sm mb-3">
            <CalendarClock className="w-4 h-4 text-emerald-600" /> Next scheduled run
          </div>
          <p className="text-lg font-bold text-slate-900">
            {formatHour(profile.run_hour_local)}{' '}
            <span className="text-sm font-medium text-slate-400">
              {profile.cadence === 'weekly' ? `every ${WEEKDAYS[profile.anchor_weekday] || 'Monday'}` : 'daily'}
            </span>
          </p>
          <p className="text-sm text-slate-500 mt-1">{profile.timezone || 'Asia/Kolkata'}</p>
          <button
            onClick={() => onNavigate('whatsapp')}
            className="mt-3 inline-flex items-center gap-1.5 text-sm font-semibold text-emerald-700 hover:text-emerald-800 cursor-pointer"
          >
            Change schedule <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </Card>
      </div>

      <Card className="p-6">
        <div className="text-slate-900 font-bold text-sm mb-4">Quick actions</div>
        <div className="flex flex-wrap gap-3">
          <button
            onClick={() => onNavigate('blog')}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:border-emerald-300 hover:bg-emerald-50 hover:text-emerald-800 transition-colors cursor-pointer"
          >
            <PenLine className="w-4 h-4" /> Write a new blog post
          </button>
          <button
            onClick={() => onNavigate('socials')}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:border-emerald-300 hover:bg-emerald-50 hover:text-emerald-800 transition-colors cursor-pointer"
          >
            <Link2 className="w-4 h-4" /> Connect a social account
          </button>
        </div>
      </Card>
    </div>
  );
};
