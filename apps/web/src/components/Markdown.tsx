"use client";

import React from "react";

/**
 * A small, safe Markdown renderer for chat answers: headings, bold, italic, `code`, fenced code, lists, quotes,
 * tables, rules, links (http/https only). It builds React elements (never raw HTML), so model output cannot inject markup.
 * A list whose items are all "**Label:** value" is drawn as a spec card, which is what quotes and reports look like.
 */

const INLINE = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\n]+\*)|(\[[^\]\n]+\]\(https?:\/\/[^)\s]+\))|(https?:\/\/[^\s<>)]+)/g;

function tidyNumber(text: string): string {
  // long decimals (23.29482944152062) read as noise: keep six places
  return text.replace(/(\d+)\.(\d{7,})/g, (_m, i: string, d: string) => `${i}.${d.slice(0, 6)}`);
}

function inline(text: string, keyBase: string): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  let last = 0;
  let n = 0;
  for (const m of Array.from(text.matchAll(INLINE))) {
    const at = m.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    const tok = m[0];
    const key = `${keyBase}-${n++}`;
    if (m[1]) {
      out.push(
        <code key={key} className="px-1.5 py-0.5 rounded bg-[#14171E] border border-[#232833] text-[#00EC97] font-mono text-[11px] break-all">
          {tidyNumber(tok.slice(1, -1))}
        </code>
      );
    } else if (m[2]) {
      out.push(<strong key={key} className="font-semibold text-[#EDEDEF]">{tok.slice(2, -2)}</strong>);
    } else if (m[3]) {
      out.push(<em key={key} className="italic text-[#D5D9E2]">{tok.slice(1, -1)}</em>);
    } else if (m[4]) {
      const mm = /^\[([^\]]+)\]\((https?:\/\/[^)]+)\)$/.exec(tok)!;
      out.push(<a key={key} href={mm[2]} target="_blank" rel="noreferrer noopener" className="text-[#00EC97] underline underline-offset-2 hover:opacity-80">{mm[1]}</a>);
    } else {
      out.push(<a key={key} href={tok} target="_blank" rel="noreferrer noopener" className="text-[#00EC97] underline underline-offset-2 break-all hover:opacity-80">{tok}</a>);
    }
    last = at + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const KV = /^\*\*([^*]+?):?\*\*:?\s*(.+)$/;

type Block =
  | { kind: "heading"; level: number; text: string }
  | { kind: "code"; lang: string; text: string }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; items: string[] }
  | { kind: "quote"; text: string }
  | { kind: "table"; rows: string[][] }
  | { kind: "rule" }
  | { kind: "p"; text: string };

function parse(source: string): Block[] {
  const lines = source.replace(/\r/g, "").split("\n");
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }
    const fence = /^```\s*([\w+-]*)\s*$/.exec(line);
    if (fence) {
      const body: string[] = [];
      i++;
      while (i < lines.length && !/^```\s*$/.test(lines[i])) body.push(lines[i++]);
      i++;
      blocks.push({ kind: "code", lang: fence[1], text: body.join("\n") });
      continue;
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(line);
    if (h) {
      blocks.push({ kind: "heading", level: h[1].length, text: h[2] });
      i++;
      continue;
    }
    if (/^\s*([-*_])\1{2,}\s*$/.test(line)) {
      blocks.push({ kind: "rule" });
      i++;
      continue;
    }
    if (/^>\s?/.test(line)) {
      const q: string[] = [];
      while (i < lines.length && /^>\s?/.test(lines[i])) q.push(lines[i++].replace(/^>\s?/, ""));
      blocks.push({ kind: "quote", text: q.join(" ") });
      continue;
    }
    if (/^\s*\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
      const rows: string[][] = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) {
        if (!/^\s*\|[\s:|-]+\|\s*$/.test(lines[i])) rows.push(lines[i].trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim()));
        i++;
      }
      blocks.push({ kind: "table", rows });
      continue;
    }
    if (/^\s*[-*+]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*[-*+]\s+/, ""));
      blocks.push({ kind: "ul", items });
      continue;
    }
    if (/^\s*\d+[.)]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*\d+[.)]\s+/, ""));
      blocks.push({ kind: "ol", items });
      continue;
    }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|```|>\s?|\s*[-*+]\s+|\s*\d+[.)]\s+)/.test(lines[i])) para.push(lines[i++]);
    blocks.push({ kind: "p", text: para.join(" ") });
  }
  return blocks;
}

export const Markdown: React.FC<{ text: string }> = ({ text }) => {
  const blocks = parse(text);
  return (
    <div className="flex flex-col gap-2.5 text-xs leading-relaxed text-[#B4BAC7]">
      {blocks.map((b, idx) => {
        const key = `b${idx}`;
        switch (b.kind) {
          case "heading":
            return (
              <div key={key} className={`flex items-center gap-2 ${idx > 0 ? "mt-1" : ""} ${b.level <= 2 ? "text-[15px]" : "text-[13px]"} font-semibold text-[#EDEDEF] tracking-tight`}>
                <span className="w-0.5 h-4 rounded bg-[#00EC97] shrink-0" />
                <span>{inline(b.text, key)}</span>
              </div>
            );
          case "code":
            return (
              <pre key={key} className="rounded-md bg-[#07080B] border border-[#1E222A] p-3 overflow-x-auto text-[11px] leading-5 font-mono text-[#C9D1D9]">
                {b.lang && <div className="text-[9px] uppercase tracking-wider text-[#555C6E] mb-1.5">{b.lang}</div>}
                <code>{b.text}</code>
              </pre>
            );
          case "rule":
            return <hr key={key} className="border-[#1E222A]" />;
          case "quote":
            return (
              <blockquote key={key} className="border-l-2 border-[#00EC97]/50 pl-3 text-[#9AA1B1] italic">
                {inline(b.text, key)}
              </blockquote>
            );
          case "table":
            return (
              <div key={key} className="overflow-x-auto rounded-md border border-[#1E222A]">
                <table className="w-full text-[11px]">
                  <thead>
                    <tr className="bg-[#0E1015] text-[#EDEDEF]">
                      {b.rows[0]?.map((c, ci) => (
                        <th key={ci} className="text-left font-semibold px-3 py-1.5">{inline(c, `${key}h${ci}`)}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {b.rows.slice(1).map((r, ri) => (
                      <tr key={ri} className="border-t border-[#1A1D24]">
                        {r.map((c, ci) => (
                          <td key={ci} className="px-3 py-1.5">{inline(c, `${key}r${ri}c${ci}`)}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          case "ol":
            return (
              <ol key={key} className="flex flex-col gap-1.5 pl-1">
                {b.items.map((it, ii) => (
                  <li key={ii} className="flex gap-2.5">
                    <span className="shrink-0 w-5 h-5 rounded-full bg-[#14171E] border border-[#232833] text-[10px] text-[#00EC97] font-mono flex items-center justify-center">{ii + 1}</span>
                    <span className="pt-0.5">{inline(it, `${key}-${ii}`)}</span>
                  </li>
                ))}
              </ol>
            );
          case "ul": {
            const pairs = b.items.map((it) => KV.exec(it));
            if (b.items.length >= 3 && pairs.every(Boolean)) {
              // a list of "**Label:** value" lines is a spec sheet: draw it like one
              return (
                <div key={key} className="rounded-lg border border-[#1E222A] bg-[#0B0D11] divide-y divide-[#171A21] overflow-hidden" data-testid="spec-card">
                  {pairs.map((p, pi) => (
                    <div key={pi} className="flex items-baseline justify-between gap-6 px-3.5 py-2">
                      <span className="text-[10px] uppercase tracking-wider text-[#6B7280] shrink-0">{p![1]}</span>
                      <span className="text-right text-[#EDEDEF]">{inline(p![2], `${key}-${pi}`)}</span>
                    </div>
                  ))}
                </div>
              );
            }
            return (
              <ul key={key} className="flex flex-col gap-1 pl-1">
                {b.items.map((it, ii) => (
                  <li key={ii} className="flex gap-2.5">
                    <span className="mt-[7px] w-1 h-1 rounded-full bg-[#00EC97] shrink-0" />
                    <span>{inline(it, `${key}-${ii}`)}</span>
                  </li>
                ))}
              </ul>
            );
          }
          default:
            return <p key={key}>{inline(b.text, key)}</p>;
        }
      })}
    </div>
  );
};
