"use client";

import { Fragment, useMemo } from "react";

const KEYWORDS = new Set(
  "select from where group by order having limit offset join left right inner outer full cross on as and or not in is null like between case when then else end distinct union all with asc desc over partition exists cast interval true false".split(" "),
);
const FUNCS = new Set("sum avg count min max round coalesce strftime date substr lower upper abs ifnull nullif extract date_trunc to_char concat length year month quarter".split(" "));

type Tok = { t: "kw" | "fn" | "str" | "num" | "cmt" | "txt"; v: string };

export function tokenizeSql(sql: string): Tok[] {
  const out: Tok[] = [];
  const re = /(--[^\n]*)|('(?:[^']|'')*')|(\b\d+(?:\.\d+)?\b)|([A-Za-z_][A-Za-z0-9_]*)|(\s+|[^\sA-Za-z0-9_']+)/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(sql))) {
    if (m[1]) out.push({ t: "cmt", v: m[1] });
    else if (m[2]) out.push({ t: "str", v: m[2] });
    else if (m[3]) out.push({ t: "num", v: m[3] });
    else if (m[4]) {
      const w = m[4].toLowerCase();
      const next = sql.slice(re.lastIndex).match(/^\s*\(/);
      out.push({ t: KEYWORDS.has(w) ? "kw" : FUNCS.has(w) && next ? "fn" : "txt", v: m[4] });
    } else out.push({ t: "txt", v: m[5] ?? m[0] });
  }
  return out;
}

const CLAUSES = new Set(["from", "where", "having", "limit", "union"]);
const JOIN_MODS = new Set(["left", "right", "inner", "full", "cross", "outer"]);

/**
 * Light pretty-printer for display/editing: one clause per line (FROM, JOIN, WHERE, GROUP BY…),
 * AND/OR of a top-level filter indented. Only touches the outer query (parenthesised subqueries stay
 * inline) and leaves SQL that already has line breaks alone.
 */
export function formatSql(sql: string): string {
  const src = sql.trim();
  if (src.includes("\n")) return src;
  const toks = tokenizeSql(src);
  const nextWord = (i: number) => {
    for (let j = i + 1; j < toks.length; j++) if (toks[j].v.trim()) return toks[j].v.toLowerCase();
    return "";
  };
  let out = "";
  let depth = 0;
  let prev = "";
  let between = false;
  let inFilter = false;
  for (let i = 0; i < toks.length; i++) {
    const k = toks[i];
    if (k.t === "kw" && depth === 0) {
      const w = k.v.toLowerCase();
      let indent: string | null = null;
      if (CLAUSES.has(w)) indent = "";
      else if ((w === "group" || w === "order") && nextWord(i) === "by") indent = "";
      else if (JOIN_MODS.has(w) && w !== "outer" && !JOIN_MODS.has(prev)) indent = "";
      else if (w === "join" && !JOIN_MODS.has(prev)) indent = "";
      else if ((w === "and" || w === "or") && inFilter && !between) indent = "  ";
      if (w === "between") between = true;
      else if (w === "and" && between) between = false;
      if (w === "where" || w === "having") inFilter = true;
      else if (indent === "") inFilter = false;
      if (indent !== null && out) out = out.replace(/\s+$/, "") + "\n" + indent;
      prev = w;
    } else if (k.t === "txt") {
      for (const ch of k.v) depth += ch === "(" ? 1 : ch === ")" ? -1 : 0;
    } else if (k.t === "kw") prev = k.v.toLowerCase();
    out += k.v;
  }
  return out;
}

export function SqlCode({ sql, className, pretty }: { sql: string; className?: string; pretty?: boolean }) {
  const toks = useMemo(() => tokenizeSql(pretty ? formatSql(sql) : sql), [sql, pretty]);
  return (
    <pre className={`overflow-x-auto font-mono text-[12.5px] leading-[1.7] text-ink-2 ${className ?? ""}`}>
      <code>
        {toks.map((k, i) => (k.t === "txt" ? <Fragment key={i}>{k.v}</Fragment> : <span key={i} className={`sql-${k.t}`}>{k.v}</span>))}
      </code>
    </pre>
  );
}
