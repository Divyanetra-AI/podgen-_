import React from 'react';
import {
  LayoutDashboard,
  PenLine,
  Mic,
  LibraryBig,
  Share2,
  Globe,
  Megaphone,
  Star,
  MessageCircle,
  Settings as SettingsIcon,
  ShieldCheck,
  Sparkles,
  LogOut,
} from 'lucide-react';

export interface NavItem {
  id: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export function buildNavGroups(isAdmin: boolean): NavGroup[] {
  const groups: NavGroup[] = [
    { label: 'Overview', items: [{ id: 'overview', label: 'Home', icon: LayoutDashboard }] },
    {
      label: 'Create',
      items: [
        { id: 'blog', label: 'Blog', icon: PenLine },
        { id: 'podcast', label: 'Podcast', icon: Mic },
      ],
    },
    {
      label: 'Manage',
      items: [
        { id: 'library', label: 'Content Library', icon: LibraryBig },
        { id: 'website', label: 'Connect Website', icon: Globe },
        { id: 'socials', label: 'Connect Socials', icon: Share2 },
        { id: 'ads', label: 'Ad Campaigns', icon: Megaphone },
        { id: 'reviews', label: 'Google Business', icon: Star },
      ],
    },
    {
      label: 'Automate',
      items: [{ id: 'whatsapp', label: 'WhatsApp Flow', icon: MessageCircle }],
    },
    {
      label: 'Account',
      items: [{ id: 'settings', label: 'Settings', icon: SettingsIcon }],
    },
  ];
  if (isAdmin) {
    groups.push({ label: '', items: [{ id: 'admin', label: 'Admin', icon: ShieldCheck }] });
  }
  return groups;
}

export const Sidebar: React.FC<{
  active: string;
  onNavigate: (id: string) => void;
  isAdmin: boolean;
  siteName: string;
  userName: string;
  onLogout: () => void;
  /** Mobile drawer state. Ignored at lg and above, where the sidebar is
      always a static column. */
  open?: boolean;
}> = ({ active, onNavigate, isAdmin, siteName, userName, onLogout, open = false }) => {
  const groups = buildNavGroups(isAdmin);
  return (
    // Off-canvas below lg, static column above it. The dashboard had no
    // responsive classes at all: a fixed w-64 sidebar took roughly 60% of a
    // phone screen and squeezed the content into an unreadable strip — stat
    // labels wrapped onto three lines and card values collapsed.
    <aside
      className={`w-64 shrink-0 h-full flex flex-col border-r border-slate-200 bg-white
        fixed inset-y-0 left-0 z-40 transition-transform duration-300 lg:static lg:translate-x-0
        ${open ? 'translate-x-0 shadow-2xl' : '-translate-x-full'}`}
    >
      <button
        onClick={() => window.goSite?.()}
        title="Go to the NetraSocial homepage"
        aria-label="Go to the NetraSocial homepage"
        className="flex items-center gap-2.5 px-5 py-5 border-b border-slate-100 text-left hover:bg-slate-50 transition-colors cursor-pointer"
      >
        <img
          src="/static/brand/netrasocial-mark.png"
          alt=""
          aria-hidden="true"
          className="h-6 w-auto object-contain shrink-0"
        />
        <div className="min-w-0">
          <div className="text-sm font-black text-slate-900 truncate">{siteName || 'NetraSocial'}</div>
          <div className="text-[11px] text-slate-400">Dashboard</div>
        </div>
      </button>

      <nav className="flex-1 overflow-y-auto py-4 px-3 space-y-5">
        {groups.map((group, gi) => (
          <div key={gi}>
            {group.label && (
              <div className="px-3 mb-1.5 text-[10.5px] font-bold uppercase tracking-wider text-slate-400">
                {group.label}
              </div>
            )}
            <div className="space-y-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                const isActive = active === item.id;
                return (
                  <button
                    key={item.id}
                    onClick={() => onNavigate(item.id)}
                    className={`w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-sm font-semibold transition-colors cursor-pointer ${
                      isActive
                        ? 'bg-emerald-50 text-emerald-800'
                        : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
                    }`}
                  >
                    <Icon className={`w-4 h-4 shrink-0 ${isActive ? 'text-emerald-600' : 'text-slate-400'}`} />
                    <span className="truncate">{item.label}</span>
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      <div className="border-t border-slate-100 px-3 py-3 space-y-1">
        <div className="flex items-center gap-2.5 px-2 py-1.5">
          <div className="w-8 h-8 rounded-full bg-emerald-600 text-white flex items-center justify-center text-xs font-bold shrink-0">
            {(userName || 'U')[0].toUpperCase()}
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-[13px] font-semibold text-slate-800 truncate">{userName || 'User'}</div>
          </div>
        </div>
        <button
          onClick={onLogout}
          className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-sm font-semibold text-slate-600 hover:bg-rose-50 hover:text-rose-600 transition-colors cursor-pointer"
        >
          <LogOut className="w-4 h-4 shrink-0" />
          <span>Sign out</span>
        </button>
      </div>
    </aside>
  );
};
