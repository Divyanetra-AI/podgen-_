import React, { useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import type { Topic } from '../types';

/** Topic ideas as a row of small squares; the arrows appear when more fit off-screen. */
export const TopicStrip: React.FC<{
  topics: Topic[] | null;
  selected: string;
  onSelect: (title: string) => void;
}> = ({ topics, selected, onSelect }) => {
  const row = useRef<HTMLDivElement>(null);
  const [more, setMore] = useState({ left: false, right: false });

  const measure = () => {
    const el = row.current;
    if (!el) return;
    setMore({ left: el.scrollLeft > 4, right: el.scrollLeft + el.clientWidth < el.scrollWidth - 4 });
  };
  useEffect(() => {
    measure();
    const el = row.current;
    if (!el) return;
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, [topics]);

  const go = (direction: 1 | -1) =>
    row.current?.scrollBy({ left: direction * row.current.clientWidth * 0.8, behavior: 'smooth' });

  const arrow = (side: 'left' | 'right') => (
    <button
      onClick={() => go(side === 'right' ? 1 : -1)}
      aria-label={side === 'right' ? 'More topic ideas' : 'Previous topic ideas'}
      className={`absolute top-1/2 z-10 -translate-y-1/2 rounded-full border border-slate-200 bg-white p-2.5 text-slate-700 shadow-md hover:border-emerald-300 hover:text-emerald-700 cursor-pointer ${
        side === 'right' ? 'right-2' : 'left-2'
      }`}
    >
      {side === 'right' ? <ChevronRight className="w-5 h-5" /> : <ChevronLeft className="w-5 h-5" />}
    </button>
  );

  return (
    <div className="relative">
      <div
        ref={row}
        onScroll={measure}
        className="flex gap-3 overflow-x-auto scroll-smooth snap-x px-5 sm:px-6 py-5 [scrollbar-width:none]"
      >
        {!topics
          ? Array.from({ length: 6 }, (_, i) => (
              <div key={i} className="size-44 shrink-0 rounded-xl bg-slate-100 animate-pulse" />
            ))
          : topics.map((t) => {
              const on = selected === t.title;
              return (
                <button
                  key={t.title}
                  onClick={() => onSelect(t.title)}
                  aria-pressed={on}
                  title={`${t.title}\n\n${t.description}`}
                  className={`size-44 shrink-0 snap-start scroll-ml-6 flex flex-col rounded-xl border p-3.5 text-left transition-colors cursor-pointer ${
                    on
                      ? 'border-emerald-600 bg-emerald-50 ring-1 ring-emerald-600'
                      : 'border-slate-200 bg-white hover:border-emerald-300 hover:bg-emerald-50/50'
                  }`}
                >
                  <span className="text-xs font-semibold text-emerald-700 truncate w-full">{t.category}</span>
                  <span className="mt-1.5 text-sm font-bold leading-snug text-slate-900 line-clamp-4">{t.title}</span>
                  <span className="mt-auto pt-1.5 text-xs leading-snug text-slate-500 line-clamp-2">{t.description}</span>
                </button>
              );
            })}
      </div>
      {more.left && arrow('left')}
      {more.right && arrow('right')}
    </div>
  );
};
