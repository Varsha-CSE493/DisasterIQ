import {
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
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

const AXIS = { stroke: '#8A99A8', fontSize: 11 }
const GRID = '#E4E0D8'
export const SERIES_COLOURS = ['#0E7C74', '#B4791C', '#B0473C', '#2F7D5B', '#6B7C8E']

const tooltipStyle = {
  borderRadius: 10,
  border: '1px solid #E4E0D8',
  fontSize: 12,
  boxShadow: '0 8px 24px -16px rgba(15,27,42,0.3)',
}

export function MiniBarChart({
  data,
  xKey,
  series,
  height = 200,
}: {
  data: Record<string, any>[]
  xKey: string
  series: { key: string; label: string; colour?: string }[]
  height?: number
}) {
  if (!data.length) {
    return <p className="px-4 py-10 text-center text-xs text-ink-400">No data recorded yet.</p>
  }
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -22 }} barCategoryGap={18}>
        <CartesianGrid strokeDasharray="3 3" stroke={GRID} vertical={false} />
        <XAxis dataKey={xKey} tick={AXIS} axisLine={false} tickLine={false} interval={0} angle={data.length > 5 ? -20 : 0} textAnchor={data.length > 5 ? 'end' : 'middle'} height={data.length > 5 ? 52 : 30} />
        <YAxis tick={AXIS} axisLine={false} tickLine={false} allowDecimals={false} />
        <Tooltip contentStyle={tooltipStyle} cursor={{ fill: '#F1EFE9' }} />
        {series.length > 1 && <Legend iconType="circle" iconSize={7} wrapperStyle={{ fontSize: 11 }} />}
        {series.map((s, index) => (
          <Bar key={s.key} dataKey={s.key} name={s.label} fill={s.colour ?? SERIES_COLOURS[index % SERIES_COLOURS.length]} radius={[4, 4, 0, 0]} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  )
}

export function MiniLineChart({
  data,
  xKey,
  series,
  height = 200,
}: {
  data: Record<string, any>[]
  xKey: string
  series: { key: string; label: string; colour?: string }[]
  height?: number
}) {
  if (!data.length) {
    return <p className="px-4 py-10 text-center text-xs text-ink-400">No time series available yet.</p>
  }
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -22 }}>
        <CartesianGrid strokeDasharray="3 3" stroke={GRID} vertical={false} />
        <XAxis dataKey={xKey} tick={AXIS} axisLine={false} tickLine={false} />
        <YAxis tick={AXIS} axisLine={false} tickLine={false} allowDecimals={false} />
        <Tooltip contentStyle={tooltipStyle} />
        {series.map((s, index) => (
          <Line
            key={s.key}
            type="monotone"
            dataKey={s.key}
            name={s.label}
            stroke={s.colour ?? SERIES_COLOURS[index % SERIES_COLOURS.length]}
            strokeWidth={2}
            dot={{ r: 2.5 }}
            activeDot={{ r: 4 }}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  )
}

export function DonutChart({
  data,
  height = 200,
  colours = SERIES_COLOURS,
}: {
  data: { key: string; label: string; count: number }[]
  height?: number
  colours?: string[]
}) {
  const total = data.reduce((sum, item) => sum + item.count, 0)
  if (!total) {
    return <p className="px-4 py-10 text-center text-xs text-ink-400">Nothing classified yet.</p>
  }
  return (
    <div className="flex items-center gap-3">
      <ResponsiveContainer width="55%" height={height}>
        <PieChart>
          <Pie data={data} dataKey="count" nameKey="label" innerRadius="58%" outerRadius="88%" paddingAngle={2} stroke="none">
            {data.map((entry, index) => (
              <Cell key={entry.key} fill={colours[index % colours.length]} />
            ))}
          </Pie>
          <Tooltip contentStyle={tooltipStyle} />
        </PieChart>
      </ResponsiveContainer>
      <ul className="flex-1 space-y-1.5 text-xs">
        {data.map((entry, index) => (
          <li key={entry.key} className="flex items-center gap-2">
            <span className="h-2 w-2 rounded-full" style={{ background: colours[index % colours.length] }} />
            <span className="flex-1 truncate text-ink-600">{entry.label}</span>
            <span className="font-medium text-ink-900">{entry.count}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
