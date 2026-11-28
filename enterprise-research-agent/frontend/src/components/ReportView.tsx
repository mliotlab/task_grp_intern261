import { useMemo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import rehypeSanitize from "rehype-sanitize";

import type { Citation } from "../api/client";

const MARKER = /\[(\d+)\]/g;
const CITE_HREF = "#cite-";

/** Turn known markers like "[2]" into links "[[2]](#cite-2)" that the renderer makes clickable. */
function linkCitations(markdown: string, known: Set<string>): string {
  return markdown.replace(MARKER, (marker, n: string) =>
    known.has(marker) ? `[${marker}](${CITE_HREF}${n})` : marker,
  );
}

interface ReportViewProps {
  markdown: string;
  citations: Citation[];
  selectedMarker: string | null;
  onSelectCitation: (citation: Citation) => void;
}

/**
 * FR-05/FR-06: renders the report Markdown. Output is sanitised (no raw HTML, scripts or event
 * handlers survive), and citation markers become buttons that open the source passage.
 */
export function ReportView({ markdown, citations, selectedMarker, onSelectCitation }: ReportViewProps) {
  const byMarker = useMemo(() => new Map(citations.map((c) => [c.marker, c])), [citations]);
  const source = useMemo(
    () => linkCitations(markdown, new Set(byMarker.keys())),
    [markdown, byMarker],
  );

  const components: Components = {
    a: ({ href, children }) => {
      if (href?.startsWith(CITE_HREF)) {
        const n = href.slice(CITE_HREF.length);
        const citation = byMarker.get(`[${n}]`);
        if (citation) {
          const where = citation.page != null ? `, page ${citation.page}` : "";
          return (
            <button
              type="button"
              className={`cite-chip${selectedMarker === citation.marker ? " is-active" : ""}`}
              aria-label={`Source ${n}: ${citation.filename}${where}`}
              aria-pressed={selectedMarker === citation.marker}
              onClick={() => onSelectCitation(citation)}
            >
              {n}
            </button>
          );
        }
      }
      return (
        <a href={href} target="_blank" rel="noreferrer noopener">
          {children}
        </a>
      );
    },
  };

  return (
    <div className="prose">
      <ReactMarkdown rehypePlugins={[rehypeSanitize]} components={components}>
        {source}
      </ReactMarkdown>
    </div>
  );
}
