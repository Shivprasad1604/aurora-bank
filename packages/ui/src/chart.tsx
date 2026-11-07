import { lazy, Suspense, useId, useState } from "react";
import { Skeleton } from "./components";

// ECharts is heavy; load it only when a chart is shown.
const ReactECharts = lazy(() => import("./echarts-core"));

export interface Series {
  name: string;
  values: number[];
  type?: "bar" | "line";
  stack?: string;
}

export const PALETTE = ["#0F5C63", "#F2A541", "#64748B", "#15803D", "#B91C1C", "#1D4ED8", "#7C3AED", "#0891B2"];

/** Chart with a takeaway title, labelled axes with units, and a "view as table" toggle (SPEC 4). */
export function ChartCard(props: {
  title: string;
  subtitle?: string;
  categories: string[];
  series: Series[];
  xLabel: string;
  yLabel: string;
  format?: (v: number) => string;
  height?: number;
  horizontal?: boolean;
}) {
  const [table, setTable] = useState(false);
  const id = useId();
  const fmt = props.format ?? ((v: number) => v.toLocaleString("en-IN"));
  const valueAxis = {
    type: "value" as const,
    name: props.yLabel,
    nameLocation: "middle" as const,
    nameGap: 56,
    axisLabel: { formatter: (v: number) => fmt(v) },
  };
  const catAxis = {
    type: "category" as const,
    data: props.categories,
    name: props.xLabel,
    nameLocation: "middle" as const,
    nameGap: 30,
  };
  const option = {
    color: PALETTE,
    aria: { enabled: true },
    tooltip: { trigger: "axis", valueFormatter: (v: number) => fmt(v) },
    legend: props.series.length > 1 ? { top: 0 } : undefined,
    grid: { left: 72, right: 16, top: props.series.length > 1 ? 36 : 16, bottom: 48, containLabel: true },
    xAxis: props.horizontal ? valueAxis : catAxis,
    yAxis: props.horizontal ? catAxis : valueAxis,
    series: props.series.map((s) => ({ name: s.name, type: s.type ?? "bar", stack: s.stack, data: s.values })),
  };
  return (
    <section className="card" aria-labelledby={id}>
      <header>
        <div>
          <h2 id={id}>{props.title}</h2>
          {props.subtitle && <div className="small muted">{props.subtitle}</div>}
        </div>
        <button type="button" className="btn secondary small" aria-pressed={table} onClick={() => setTable(!table)}>
          {table ? "View as chart" : "View as table"}
        </button>
      </header>
      {table ? (
        <div className="table-wrap">
          <table className="data">
            <caption className="sr-only">{props.title}</caption>
            <thead>
              <tr>
                <th scope="col">{props.xLabel}</th>
                {props.series.map((s) => (
                  <th scope="col" className="num" key={s.name}>
                    {s.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {props.categories.map((c, i) => (
                <tr key={c}>
                  <th scope="row">{c}</th>
                  {props.series.map((s) => (
                    <td className="num" key={s.name}>
                      {fmt(s.values[i] ?? 0)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        // The box keeps the chart's height while ECharts loads lazily, so nothing below it shifts.
        <div
          role="img"
          aria-label={`${props.title}. Use "View as table" for the numbers.`}
          style={{ minHeight: props.height ?? 280 }}
        >
          <Suspense fallback={<Skeleton lines={4} height={24} label="Loading chart" />}>
            <ReactECharts option={option} style={{ height: props.height ?? 280 }} notMerge />
          </Suspense>
        </div>
      )}
    </section>
  );
}
