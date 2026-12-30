import React, { useMemo } from 'react';
import DOMPurify from 'dompurify';
import { marked } from 'marked';

/** Markdown (AI-written or edited by hand) as formatted, script-free HTML. */
export const Article: React.FC<{ markdown: string }> = ({ markdown }) => {
  const html = useMemo(
    () => DOMPurify.sanitize(marked.parse(markdown, { async: false })),
    [markdown]
  );
  return <div className="article" dangerouslySetInnerHTML={{ __html: html }} />;
};
