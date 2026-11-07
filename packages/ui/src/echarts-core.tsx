/* Tree-shaken ECharts: only the chart types and components Aurora uses. */
import { BarChart, LineChart } from "echarts/charts";
import { AriaComponent, GridComponent, LegendComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import ReactEChartsCore from "echarts-for-react/lib/core";
import type { CSSProperties } from "react";

echarts.use([BarChart, LineChart, GridComponent, TooltipComponent, LegendComponent, AriaComponent, CanvasRenderer]);

export default function EChart(props: { option: object; style?: CSSProperties; notMerge?: boolean }) {
  return <ReactEChartsCore echarts={echarts} option={props.option} style={props.style} notMerge={props.notMerge} />;
}
