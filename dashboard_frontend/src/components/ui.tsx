import React from 'react';
import { Loader2 } from 'lucide-react';

export const Card: React.FC<{ children: React.ReactNode; className?: string }> = ({
  children,
  className = '',
}) => (
  <div className={`bg-white border border-slate-200 rounded-2xl shadow-sm ${className}`}>
    {children}
  </div>
);

export const CardHeader: React.FC<{ title: string; sub?: string; action?: React.ReactNode }> = ({
  title,
  sub,
  action,
}) => (
  <div className="flex items-start justify-between gap-4 px-6 py-5 border-b border-slate-100">
    <div>
      <h3 className="text-[15px] font-bold text-slate-900">{title}</h3>
      {sub && <p className="text-[13px] text-slate-500 mt-0.5">{sub}</p>}
    </div>
    {action}
  </div>
);

export const Button: React.FC<
  React.ButtonHTMLAttributes<HTMLButtonElement> & {
    variant?: 'primary' | 'secondary' | 'danger' | 'ghost';
    loading?: boolean;
  }
> = ({ variant = 'primary', loading, children, className = '', disabled, ...rest }) => {
  const styles: Record<string, string> = {
    primary:
      'bg-emerald-600 text-white hover:bg-emerald-700 shadow-sm shadow-emerald-600/20 disabled:bg-emerald-300',
    secondary:
      'bg-white text-slate-700 border border-slate-200 hover:border-slate-300 hover:bg-slate-50 disabled:opacity-50',
    danger: 'bg-white text-rose-600 border border-rose-200 hover:bg-rose-50 disabled:opacity-50',
    ghost: 'text-slate-500 hover:text-slate-800 hover:bg-slate-100 disabled:opacity-50',
  };
  return (
    <button
      className={`inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold transition-colors cursor-pointer disabled:cursor-not-allowed ${styles[variant]} ${className}`}
      disabled={disabled || loading}
      {...rest}
    >
      {loading && <Loader2 className="w-4 h-4 animate-spin" />}
      {children}
    </button>
  );
};

export const Field: React.FC<{ label: string; hint?: string; children: React.ReactNode }> = ({
  label,
  hint,
  children,
}) => (
  <div>
    <label className="block text-[11px] font-bold uppercase tracking-wide text-slate-500 mb-1.5">
      {label}
    </label>
    {children}
    {hint && <p className="text-xs text-slate-400 mt-1.5">{hint}</p>}
  </div>
);

export const inputClass =
  'w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 outline-none transition-colors focus:border-emerald-500 focus:bg-white focus:ring-4 focus:ring-emerald-500/10 placeholder:text-slate-400';

export const Input: React.FC<React.InputHTMLAttributes<HTMLInputElement>> = ({
  className = '',
  ...rest
}) => <input className={`${inputClass} ${className}`} {...rest} />;

export const Select: React.FC<React.SelectHTMLAttributes<HTMLSelectElement>> = ({
  className = '',
  children,
  ...rest
}) => (
  <select className={`${inputClass} cursor-pointer ${className}`} {...rest}>
    {children}
  </select>
);

export const Textarea: React.FC<React.TextareaHTMLAttributes<HTMLTextAreaElement>> = ({
  className = '',
  ...rest
}) => <textarea className={`${inputClass} resize-y ${className}`} {...rest} />;

const badgeColors: Record<string, string> = {
  slate: 'bg-slate-100 text-slate-600 border-slate-200',
  emerald: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  amber: 'bg-amber-50 text-amber-700 border-amber-200',
  rose: 'bg-rose-50 text-rose-700 border-rose-200',
  blue: 'bg-blue-50 text-blue-700 border-blue-200',
};

export const Badge: React.FC<{ color?: keyof typeof badgeColors; children: React.ReactNode }> = ({
  color = 'slate',
  children,
}) => (
  <span
    className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${badgeColors[color]}`}
  >
    {children}
  </span>
);

export const Spinner: React.FC<{ label?: string }> = ({ label }) => (
  <div className="flex items-center gap-2 text-sm text-slate-500 py-8 justify-center">
    <Loader2 className="w-4 h-4 animate-spin" />
    {label || 'Loading…'}
  </div>
);

export const EmptyState: React.FC<{ icon?: React.ReactNode; title: string; sub?: string }> = ({
  icon,
  title,
  sub,
}) => (
  <div className="flex flex-col items-center justify-center text-center py-14 px-6">
    {icon && <div className="mb-3 text-slate-300">{icon}</div>}
    <p className="text-sm font-semibold text-slate-700">{title}</p>
    {sub && <p className="text-[13px] text-slate-400 mt-1 max-w-sm">{sub}</p>}
  </div>
);

export const ErrorBanner: React.FC<{ message: string }> = ({ message }) => (
  <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
    {message}
  </div>
);

export const PageHeader: React.FC<{ title: string; sub?: string; action?: React.ReactNode }> = ({
  title,
  sub,
  action,
}) => (
  <div className="flex items-start justify-between gap-4 mb-6">
    <div>
      <h1 className="text-2xl font-black text-slate-900 tracking-tight">{title}</h1>
      {sub && <p className="text-sm text-slate-500 mt-1">{sub}</p>}
    </div>
    {action}
  </div>
);
