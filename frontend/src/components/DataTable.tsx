import { useMemo, useState } from "react";
import type { ColumnInfo } from "../types";
import { fmt } from "./ChartView";

const PAGE = 25;

function toCsv(columns: ColumnInfo[], rows: Record<string, unknown>[]) {
  const esc = (v: unknown) => {
    const s = v == null ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return [columns.map((c) => esc(c.name)).join(","), ...rows.map((r) => columns.map((c) => esc(r[c.name])).join(","))].join("\n");
}

export default function DataTable({ columns, rows }: { columns: ColumnInfo[]; rows: Record<string, unknown>[] }) {
  const [page, setPage] = useState(0);
  const [sort, setSort] = useState<{ col: string; dir: 1 | -1 } | null>(null);

  const sorted = useMemo(() => {
    if (!sort) return rows;
    return [...rows].sort((a, b) => {
      const av = a[sort.col];
      const bv = b[sort.col];
      if (av == null) return 1;
      if (bv == null) return -1;
      return (av < bv ? -1 : av > bv ? 1 : 0) * sort.dir;
    });
  }, [rows, sort]);

  const pages = Math.max(1, Math.ceil(sorted.length / PAGE));
  const view = sorted.slice(page * PAGE, page * PAGE + PAGE);

  function download() {
    const blob = new Blob([toCsv(columns, rows)], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "result.csv";
    a.click();
    URL.revokeObjectURL(a.href);
  }

  return (
    <div className="table-wrap">
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              {columns.map((c) => (
                <th
                  key={c.name}
                  className={c.kind === "number" ? "num" : ""}
                  onClick={() => setSort((s) => ({ col: c.name, dir: s?.col === c.name && s.dir === 1 ? -1 : 1 }))}
                >
                  {c.name}
                  {sort?.col === c.name ? (sort.dir === 1 ? " ▲" : " ▼") : ""}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {view.map((r, i) => (
              <tr key={i}>
                {columns.map((c) => (
                  <td key={c.name} className={c.kind === "number" ? "num" : ""}>
                    {c.kind === "number" && typeof r[c.name] === "number"
                      ? (r[c.name] as number).toLocaleString(undefined, { maximumFractionDigits: 2 })
                      : fmt(r[c.name])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="table-footer small">
        <button className="link" onClick={download}>
          ⬇ CSV
        </button>
        {pages > 1 && (
          <span>
            <button className="link" disabled={page === 0} onClick={() => setPage(page - 1)}>
              ‹ Prev
            </button>{" "}
            {page + 1} / {pages}{" "}
            <button className="link" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>
              Next ›
            </button>
          </span>
        )}
      </div>
    </div>
  );
}
