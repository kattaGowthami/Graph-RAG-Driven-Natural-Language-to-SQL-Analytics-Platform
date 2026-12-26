import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ChartSpec, ColumnInfo } from "../types";

// Validated categorical palette (fixed order, never cycled). See dataviz reference palette.
const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
const OTHER = "#9c9c9c";
const GRID = "#dde4ec";
const AXIS = "#55657a";
const MAX_SERIES = 7; // the 8th slot becomes "Other"

type Row = Record<string, unknown>;

export function fmt(v: unknown): string {
  if (typeof v === "number") {
    const abs = Math.abs(v);
    if (abs >= 1e9) return `${(v / 1e9).toFixed(1)}B`;
    if (abs >= 1e6) return `${(v / 1e6).toFixed(1)}M`;
    if (abs >= 1e4) return `${(v / 1e3).toFixed(1)}K`;
    return Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 2 });
  }
  return v == null ? "—" : String(v);
}

function label(name: string) {
  return name.replace(/_/g, " ");
}

/** Long format (x, series, y) → wide format (x, seriesA, seriesB, …), folding extra series into "Other". */
function pivot(rows: Row[], x: string, series: string, y: string): { data: Row[]; keys: string[] } {
  const totals = new Map<string, number>();
  for (const r of rows) totals.set(String(r[series]), (totals.get(String(r[series])) ?? 0) + Number(r[y] ?? 0));
  const ranked = [...totals.entries()].sort((a, b) => b[1] - a[1]).map(([k]) => k);
  const keep = ranked.length > MAX_SERIES + 1 ? ranked.slice(0, MAX_SERIES) : ranked;
  const keepSet = new Set(keep);
  const byX = new Map<string, Row>();
  for (const r of rows) {
    const xv = String(r[x]);
    const row = byX.get(xv) ?? { [x]: r[x] };
    const s = keepSet.has(String(r[series])) ? String(r[series]) : "Other";
    row[s] = Number(row[s] ?? 0) + Number(r[y] ?? 0);
    byX.set(xv, row);
  }
  const keys = keepSet.size < ranked.length ? [...keep, "Other"] : keep;
  return { data: [...byX.values()], keys };
}

function colorFor(key: string, i: number) {
  return key === "Other" ? OTHER : SERIES[i % SERIES.length];
}

const tooltipStyle = {
  contentStyle: { borderRadius: 4, border: "1px solid #c5d0dc", fontSize: 13 },
  formatter: (v: unknown, name: unknown) => [fmt(v), label(String(name))] as [string, string],
};

export default function ChartView({ spec, columns, rows }: { spec: ChartSpec; columns: ColumnInfo[]; rows: Row[] }) {
  const x = spec.x_field ?? columns.find((c) => c.kind !== "number")?.name ?? columns[0]?.name;
  let data: Row[] = rows;
  let keys = spec.y_fields;

  if (spec.chart_type === "kpi") {
    const field = spec.y_fields[0] ?? columns.find((c) => c.kind === "number")?.name;
    const value = field ? rows[0]?.[field] : undefined;
    return (
      <div className="kpi">
        <div className="kpi-value">{fmt(value)}</div>
        <div className="kpi-label">{field ? label(field) : spec.title}</div>
      </div>
    );
  }

  if (spec.series_field && x && spec.y_fields[0]) {
    ({ data, keys } = pivot(rows, x, spec.series_field, spec.y_fields[0]));
  } else {
    keys = keys.slice(0, MAX_SERIES);
  }
  const showLegend = keys.length >= 2;
  const axisProps = { stroke: AXIS, fontSize: 12, tickLine: false, axisLine: { stroke: GRID } };

  let chart: React.ReactElement;
  switch (spec.chart_type) {
    case "line":
    case "area": {
      const Chart = spec.chart_type === "line" ? LineChart : AreaChart;
      chart = (
        <Chart data={data} margin={{ top: 8, right: 16, bottom: 4, left: 4 }}>
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey={x} {...axisProps} minTickGap={24} />
          <YAxis {...axisProps} tickFormatter={fmt} width={56} />
          <Tooltip {...tooltipStyle} cursor={{ stroke: AXIS, strokeDasharray: "3 3" }} />
          {showLegend && <Legend formatter={label} />}
          {keys.map((k, i) =>
            spec.chart_type === "line" ? (
              <Line key={k} dataKey={k} stroke={colorFor(k, i)} strokeWidth={2} dot={data.length <= 24 ? { r: 4 } : false}
                activeDot={{ r: 5, stroke: "#fff", strokeWidth: 2 }} type="monotone" />
            ) : (
              <Area key={k} dataKey={k} stroke={colorFor(k, i)} fill={colorFor(k, i)} fillOpacity={0.15}
                strokeWidth={2} type="monotone" />
            ),
          )}
        </Chart>
      );
      break;
    }
    case "pie": {
      const y = keys[0];
      const slices = data.slice(0, 8);
      chart = (
        <PieChart>
          <Tooltip {...tooltipStyle} />
          <Legend formatter={(v) => String(v)} />
          <Pie data={slices} dataKey={y} nameKey={x} innerRadius="45%" outerRadius="80%" paddingAngle={1}
            stroke="#fff" strokeWidth={2} label={({ percent }) => `${((percent ?? 0) * 100).toFixed(0)}%`}>
            {slices.map((_, i) => (
              <Cell key={i} fill={SERIES[i % SERIES.length]} />
            ))}
          </Pie>
        </PieChart>
      );
      break;
    }
    case "scatter": {
      const yKey = keys[0];
      chart = (
        <ScatterChart margin={{ top: 8, right: 16, bottom: 4, left: 4 }}>
          <CartesianGrid stroke={GRID} />
          <XAxis dataKey={x} type="number" name={label(x ?? "")} {...axisProps} tickFormatter={fmt} />
          <YAxis dataKey={yKey} type="number" name={label(yKey)} {...axisProps} tickFormatter={fmt} width={56} />
          <Tooltip {...tooltipStyle} />
          <Scatter data={data} fill={SERIES[0]} stroke="#fff" strokeWidth={2} />
        </ScatterChart>
      );
      break;
    }
    case "horizontal_bar": {
      chart = (
        <BarChart data={data} layout="vertical" margin={{ top: 8, right: 24, bottom: 4, left: 4 }} barCategoryGap={4}>
          <CartesianGrid stroke={GRID} horizontal={false} />
          <XAxis type="number" {...axisProps} tickFormatter={fmt} />
          <YAxis type="category" dataKey={x} {...axisProps} width={150} interval={0} />
          <Tooltip {...tooltipStyle} cursor={{ fill: "rgba(0,0,0,0.04)" }} />
          {showLegend && <Legend formatter={label} />}
          {keys.map((k, i) => (
            <Bar key={k} dataKey={k} fill={colorFor(k, i)} radius={[0, 4, 4, 0]} maxBarSize={22} />
          ))}
        </BarChart>
      );
      break;
    }
    default: {
      chart = (
        <BarChart data={data} margin={{ top: 8, right: 16, bottom: 4, left: 4 }} barGap={2}>
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey={x} {...axisProps} interval="preserveStartEnd" />
          <YAxis {...axisProps} tickFormatter={fmt} width={56} />
          <Tooltip {...tooltipStyle} cursor={{ fill: "rgba(0,0,0,0.04)" }} />
          {showLegend && <Legend formatter={label} />}
          {keys.map((k, i) => (
            <Bar key={k} dataKey={k} fill={colorFor(k, i)} radius={[4, 4, 0, 0]} maxBarSize={48} />
          ))}
        </BarChart>
      );
    }
  }

  const height = spec.chart_type === "horizontal_bar" ? Math.max(260, Math.min(data.length, 30) * 26 + 40) : 320;
  return (
    <figure className="chart">
      <figcaption>{spec.title}</figcaption>
      <ResponsiveContainer width="100%" height={height}>
        {chart}
      </ResponsiveContainer>
    </figure>
  );
}
