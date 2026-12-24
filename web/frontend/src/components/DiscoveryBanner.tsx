import { memo, ReactNode } from 'react'
import { CalendarDays } from 'lucide-react'

// Interpolating the Bézier handles of each edge keeps the linework sharp at any density.
function ribbon(from: number[], to: number[], steps: number) {
  return Array.from({ length: steps + 1 }, (_, index) => {
    const t = index / steps
    const points = from.map((x, i) => (x + (to[i] - x) * t).toFixed(1))
    return (
      <path
        key={index}
        d={`M${points.slice(0, 2).join(' ')} C${points.slice(2).join(' ')}`}
      />
    )
  })
}

const ResearchWave = memo(function ResearchWave() {
  return (
    <svg
      className="research-wave"
      viewBox="0 0 790 230"
      fill="none"
      aria-hidden="true"
      preserveAspectRatio="none"
    >
      <defs>
        <linearGradient
          id="silk"
          x1="0"
          x2="790"
          gradientUnits="userSpaceOnUse"
        >
          <stop stopColor="#69baff" stopOpacity="0" />
          <stop offset=".3" stopColor="#60bcfa" stopOpacity=".6" />
          <stop offset=".55" stopColor="#397dfd" />
          <stop offset=".82" stopColor="#234fee" />
          <stop offset="1" stopColor="#53acff" />
        </linearGradient>
        <pattern
          id="paper-grid"
          width="16"
          height="16"
          patternUnits="userSpaceOnUse"
        >
          <circle cx="4" cy="4" r=".85" fill="#5185ed" opacity=".26" />
        </pattern>
        <radialGradient id="orb" cx=".33" cy=".22" r=".8">
          <stop stopColor="#e3fbff" />
          <stop offset=".42" stopColor="#59aaff" />
          <stop offset="1" stopColor="#2747df" />
        </radialGradient>
      </defs>
      <path fill="url(#paper-grid)" d="M0 0h790v230H0z" />
      <g stroke="url(#silk)" strokeWidth=".8">
        <g opacity=".46">
          {ribbon(
            [0, 154, 160, 110, 200, 239, 351, 160, 516, 75, 588, -63, 810, 132],
            [0, 215, 177, 227, 262, 53, 409, 160, 519, 240, 710, 271, 810, 87],
            38
          )}
        </g>
        <g opacity=".85">
          {ribbon(
            [0, 185, 156, 214, 260, 260, 417, 198, 572, 137, 625, -71, 810, 96],
            [0, 247, 157, 144, 248, 97, 392, 166, 549, 242, 664, 263, 810, 30],
            74
          )}
        </g>
        <g opacity=".65">
          {ribbon(
            [0, 245, 203, 259, 343, 73, 497, 125, 618, 166, 719, 258, 810, 139],
            [0, 222, 222, 137, 306, 320, 522, 208, 675, 129, 732, 52, 810, 87],
            30
          )}
        </g>
      </g>
      <g stroke="#4975fa" strokeWidth=".85" opacity=".62">
        <path d="M226 167Q491 -83 732 107" strokeDasharray="3 5" />
        <path d="M368 255Q426 77 788 21" />
      </g>
      {[
        [371, 64, 4],
        [523, 107, 8],
        [681, 44, 5],
        [713, 182, 3],
        [289, 149, 3]
      ].map(([x, y, r]) => (
        <g key={x}>
          <circle
            cx={x}
            cy={y}
            r={r + 5}
            fill="#d8eaff"
            opacity=".65"
            stroke="#75baff"
          />
          <circle cx={x} cy={y} r={r} fill="url(#orb)" />
        </g>
      ))}
    </svg>
  )
})

export default function DiscoveryBanner({ children }: { children: ReactNode }) {
  const date = new Date()
  return (
    <header className="discovery-banner">
      <ResearchWave />
      <div className="banner-copy">
        <time dateTime={date.toLocaleDateString('sv-SE')}>
          <CalendarDays size={14} />
          {date.toLocaleDateString('zh-CN', {
            year: 'numeric',
            month: 'long',
            day: 'numeric'
          })}
          <span aria-hidden="true">/</span>
          {date.toLocaleDateString('zh-CN', { weekday: 'long' })}
        </time>
        <h1>探索研究前沿</h1>
        {children}
      </div>
    </header>
  )
}
