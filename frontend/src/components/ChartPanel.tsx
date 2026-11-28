import { useMemo } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, Pie, PieChart, Area, AreaChart,
  Cell, Tooltip, XAxis, YAxis, ResponsiveContainer, Legend } from "recharts";

type ChartType = "bar" | "line" | "pie" | "area" | "donut";

export default function ChartPanel({ data, xAxis, yAxis, type }: {
  data: Record<string, unknown>[]; xAxis: string; yAxis: string; type: ChartType;
}) {
  const colors = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)"];
  const chartData = useMemo(() => data.map((row, index) => ({
    name: String(row[xAxis] ?? index + 1),
    value: Number(row[yAxis] ?? 0),
  })), [data, xAxis, yAxis]);
  if (!chartData.length) return <div className="chart-empty-state" role="status">
    Choose a numeric value column, then generate a chart from the active worksheet.
  </div>;

  return (
    <div className="chart-canvas" role="img" aria-label={`${type} chart of ${yAxis} by ${xAxis}`}>
      <ResponsiveContainer width="100%" height="100%">
        {type === "line" ? (
          <LineChart data={chartData}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="name" interval="preserveStartEnd" />
            <YAxis width={55} /><Tooltip formatter={value => [Number(value).toLocaleString(), yAxis]} />
            <Legend formatter={() => yAxis} /><Line type="monotone" dataKey="value" name={yAxis} stroke="var(--chart-1)" strokeWidth={2.5} /></LineChart>
        ) : type === "pie" || type === "donut" ? (
          <PieChart><Tooltip formatter={value => [Number(value).toLocaleString(), yAxis]} /><Legend />
            <Pie data={chartData} dataKey="value" nameKey="name" cx="50%" cy="50%" innerRadius={type === "donut" ? 55 : 0} outerRadius={95}>
            {chartData.map((_, index) => <Cell key={index} fill={colors[index % colors.length]} />)}
          </Pie>
          </PieChart>
        ) : type === "area" ? (
          <AreaChart data={chartData}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="name" interval="preserveStartEnd" />
            <YAxis width={55} /><Tooltip formatter={value => [Number(value).toLocaleString(), yAxis]} />
            <Legend formatter={() => yAxis} /><Area type="monotone" dataKey="value" name={yAxis} fill="var(--chart-2)" stroke="var(--chart-1)" /></AreaChart>
        ) : (
          <BarChart data={chartData}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="name" interval="preserveStartEnd" />
            <YAxis width={55} /><Tooltip formatter={value => [Number(value).toLocaleString(), yAxis]} />
            <Legend formatter={() => yAxis} /><Bar dataKey="value" name={yAxis} fill="var(--chart-1)" radius={[5, 5, 0, 0]} /></BarChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}
