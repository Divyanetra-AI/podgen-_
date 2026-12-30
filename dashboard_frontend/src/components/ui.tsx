import React, { useEffect, useId, useState, useSyncExternalStore } from 'react';
import { AlertCircle, CheckCircle2, Loader2, RefreshCw } from 'lucide-react';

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
  <div className="flex flex-wrap items-start justify-between gap-4 px-5 sm:px-6 py-5 border-b border-slate-100">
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
}) => {
  const id = useId();
  // Tie the label to a lone input so clicking it (and screen readers) work.
  // A field made of several controls keeps a plain caption.
  const single = React.isValidElement<{ id?: string }>(children) && typeof children.type !== 'string';
  return (
    <div>
      <label
        htmlFor={single ? id : undefined}
        className="block text-[11px] font-bold uppercase tracking-wide text-slate-500 mb-1.5"
      >
        {label}
      </label>
      {single ? React.cloneElement(children as React.ReactElement<{ id?: string }>, { id }) : children}
      {hint && <p className="text-xs text-slate-500 mt-1.5">{hint}</p>}
    </div>
  );
};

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

/** Placeholder rows, shown only the very first time something loads. */
export const SkeletonRows: React.FC<{ rows?: number; className?: string }> = ({ rows = 3, className = 'h-20' }) => (
  <div className="space-y-3" role="status" aria-label="Loading">
    {Array.from({ length: rows }, (_, i) => (
      <div key={i} className={`rounded-2xl bg-slate-100 animate-pulse ${className}`} />
    ))}
  </div>
);

export const LoadError: React.FC<{ message?: string; onRetry: () => void }> = ({ message, onRetry }) => (
  <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
    <span>Couldn’t load this. {message}</span>
    <button onClick={onRetry} className="inline-flex items-center gap-1.5 font-semibold hover:underline cursor-pointer">
      <RefreshCw className="w-3.5 h-3.5" /> Try again
    </button>
  </div>
);

/** Small "updating" hint for a background refresh; the content stays usable. */
export const RefreshButton: React.FC<{ busy: boolean; onClick: () => void }> = ({ busy, onClick }) => (
  <button
    onClick={onClick}
    disabled={busy}
    className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-500 hover:text-emerald-700 cursor-pointer disabled:cursor-default"
  >
    <RefreshCw className={`w-3.5 h-3.5 ${busy ? 'animate-spin' : ''}`} /> {busy ? 'Updating' : 'Refresh'}
  </button>
);

/**
 * A button that asks once more before doing something hard to undo. The first
 * click arms it; it disarms by itself after a few seconds.
 */
export const ConfirmButton: React.FC<
  React.ComponentProps<typeof Button> & { confirmLabel: string; onConfirm: () => void }
> = ({ confirmLabel, onConfirm, children, variant = 'secondary', ...rest }) => {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (!armed) return;
    const t = setTimeout(() => setArmed(false), 4000);
    return () => clearTimeout(t);
  }, [armed]);
  return (
    <Button
      {...rest}
      variant={armed ? 'danger' : variant}
      onClick={() => {
        if (!armed) return setArmed(true);
        setArmed(false);
        onConfirm();
      }}
    >
      {armed ? confirmLabel : children}
    </Button>
  );
};

export const Tabs = <T extends string>({
  value,
  onChange,
  items,
}: {
  value: T;
  onChange: (id: NoInfer<T>) => void;
  items: Array<{ id: NoInfer<T>; label: string; count?: number }>;
}) => (
  <div className="flex gap-2 overflow-x-auto pb-1 -mb-1">
    {items.map((t) => (
      <button
        key={t.id}
        onClick={() => onChange(t.id)}
        aria-pressed={value === t.id}
        className={`shrink-0 px-3.5 py-1.5 rounded-full text-sm font-semibold border transition-colors cursor-pointer ${
          value === t.id
            ? 'bg-emerald-600 border-emerald-600 text-white'
            : 'bg-white border-slate-200 text-slate-600 hover:border-slate-300'
        }`}
      >
        {t.label}
        {t.count !== undefined && <span className="ml-1.5 opacity-70 tabular-nums">{t.count}</span>}
      </button>
    ))}
  </div>
);

// ── Toasts ───────────────────────────────────────────────────────────────────
type ToastItem = { id: number; text: string; bad?: boolean };
let toasts: ToastItem[] = [];
let nextToast = 1;
const toastListeners = new Set<() => void>();
const setToasts = (next: ToastItem[]) => {
  toasts = next;
  toastListeners.forEach((l) => l());
};
export function toast(text: string, bad = false) {
  const id = nextToast++;
  setToasts([...toasts, { id, text, bad }]);
  setTimeout(() => setToasts(toasts.filter((t) => t.id !== id)), bad ? 6000 : 3000);
}
export const Toaster: React.FC = () => {
  const items = useSyncExternalStore(
    (l) => {
      toastListeners.add(l);
      return () => {
        toastListeners.delete(l);
      };
    },
    () => toasts
  );
  return (
    <div className="fixed bottom-5 right-5 z-[60] flex flex-col gap-2 max-w-[calc(100vw-2.5rem)]" role="status">
      {items.map((t) => (
        <div
          key={t.id}
          className="flex items-center gap-2.5 rounded-xl bg-slate-900 text-white text-sm font-medium px-4 py-3 shadow-lg"
        >
          {t.bad ? (
            <AlertCircle className="w-4 h-4 text-rose-400 shrink-0" />
          ) : (
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
          )}
          {t.text}
        </div>
      ))}
    </div>
  );
};

export const EmptyState: React.FC<{
  icon?: React.ReactNode;
  title: string;
  sub?: string;
  action?: React.ReactNode;
}> = ({ icon, title, sub, action }) => (
  <div className="flex flex-col items-center justify-center text-center py-14 px-6">
    {icon && <div className="mb-3 text-slate-300">{icon}</div>}
    <p className="text-sm font-semibold text-slate-700">{title}</p>
    {sub && <p className="text-[13px] text-slate-500 mt-1 max-w-sm">{sub}</p>}
    {action && <div className="mt-4">{action}</div>}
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
  <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3 mb-6">
    <div>
      <h1 className="text-2xl font-black text-slate-900 tracking-tight">{title}</h1>
      {sub && <p className="text-sm text-slate-500 mt-1 max-w-2xl">{sub}</p>}
    </div>
    {action}
  </div>
);
